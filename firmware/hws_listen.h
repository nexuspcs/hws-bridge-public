#pragma once
// Listen-only decoder for the RS485 port of an iStore 270 L, the plug its Wi-Fi dongle uses.
//
// Worked out by other owners and confirmed on mine, see docs/messages.md for who found what: 9600 baud, 8N1,
// Modbus RTU. Dongle or no dongle, the heater's controller keeps sending three messages to address 99, 189 bytes each:
//
//   63 10 07 D1 00 5A B4 <180 data bytes> <checksum>   registers 2001-2090: live readings
//   63 10 03 E9 ...                                    registers 1001-1090: settings
//   63 10 04 43 ...                                    registers 1091-1180: settings, timers, clock
//
// So the board can show temperatures, mode, setpoint and faults without ever sending anything. Nothing here writes to
// the port. pretend() only builds bytes for the desk (hws-bridge-rehearsal.yaml, hws-bridge-selftest.yaml).
//
// The class is plain C++, so it can be tested on a computer: tests/run.sh

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <string>
#include <vector>

namespace hws {

inline uint16_t crc16(const uint8_t *d, size_t n) {
  uint16_t c = 0xFFFF;
  while (n--) {
    c ^= *d++;
    for (int k = 0; k < 8; k++)
      c = (c & 1) ? (c >> 1) ^ 0xA001 : c >> 1;
  }
  return c;
}

enum class Verdict : uint8_t { STARTING, GOOD, QUIET, SWAPPED, STUCK_LOW, GARBLED };

class Listener {
 public:
  static constexpr uint32_t WINDOW_MS = 10000;     // one verdict every 10 s
  static constexpr uint32_t STALE_MS = 120000;     // readings go blank after 2 min without one
  static constexpr size_t MAX_FRAME = 256;
  static constexpr size_t HEARD_MAX = 2048;        // bytes recorded per window
  static constexpr uint32_t PAUSE_MS = 30;         // silence that separates two messages in the recording
  static constexpr size_t LOG_LINE = 400;          // ESPHome cuts log lines at 512 characters
  static constexpr int STATUS_MIN = 20;            // registers: the heater's status messages carry 90
  static constexpr size_t STEADY_OF = 15;          // steady(): the last 15 readings, about 100 seconds of them
  static constexpr int STEADY_NEED = 10;           // two thirds of them have to disagree before a new number shows
  static constexpr int STEADY_JUMP = 4;            // 2 degrees, twice in a row: more than any flicker, so it's real

  // ---- input -------------------------------------------------------------
  void feed(const uint8_t *d, size_t n, uint32_t now) {
    win_bytes_ += n;
    win_ff_ += std::count(d, d + n, 0xFF);
    record_(d, n, now);
    buf_.insert(buf_.end(), d, d + n);
    scan_(now);
  }

  // Level of the RX pin, sampled regularly: a healthy line rests high.
  void sample(bool high) {
    win_samples_++;
    win_high_ += high;
  }

  // Call often; closes a 10 s window and writes one summary line.
  void tick(uint32_t now) {
    if (!started_) {
      started_ = true;
      win_start_ = now;
    }
    if (now - win_start_ < WINDOW_MS)
      return;
    now_ = now;
    verdict_ = judge_();
    status_ = status_text_();
    say_(summary_());
    // Whatever the heater turns out to say, the log must hold enough of it to work out what it means.
    if (verdict_ == Verdict::GARBLED)
      say_heard_();                                  // nothing recognised: everything heard
    else if (junk_bytes_ >= 8 && junk_lines_++ < 200)
      say_("JUNK " + junk_);                         // what wasn't part of a good message
    junk_.clear();
    junk_bytes_ = 0;
    heard_.clear();
    pauses_.clear();
    win_start_ = now;
    win_bytes_ = win_ff_ = win_frames_ = win_damaged_ = win_samples_ = win_high_ = 0;
  }

  // ---- output ------------------------------------------------------------
  Verdict verdict() const { return verdict_; }
  const std::string &status() const { return status_; }       // short, for the dashboard
  uint32_t good_messages() const { return frames_; }

  bool next_line(std::string &out) {                           // for the log
    if (lines_.empty())
      return false;
    out = std::move(lines_.front());
    lines_.pop_front();
    return true;
  }

  // Raw register, or -1 when it has not been heard (recently).
  int raw(uint16_t reg) const {
    int b = block_(reg);
    if (b < 0 || !seen_[b] || !live_())
      return -1;
    return regs_[slot_(reg)];
  }
  // Temperature registers: (raw - 60) / 2. Out-of-range means "no such sensor".
  float temp(uint16_t reg) const {
    int r = raw(reg);
    return r < 1 || r > 254 ? NAN : (r - 60) * 0.5f;
  }
  // The same for the outside air and both tank temperatures, without the flicker. Between two of its steps the
  // heater's own reading hops back and forth (62.5, 64.0, 62.5 within seconds, while its panel stands still at
  // 62.5). See steady_() for the rule.
  float steady(uint16_t reg) const {
    if (reg < 2019 || reg > 2021 || raw(reg) < 0)
      return temp(reg);
    const int r = calm_[reg - 2019].shown;
    return r < 1 || r > 254 ? NAN : (r - 60) * 0.5f;
  }
  // One bit of a register: 1, 0, or -1 for unknown.
  int flag(uint16_t reg, int bit) const {
    int r = raw(reg);
    return r < 0 ? -1 : (r >> bit) & 1;
  }
  std::string mode() const {
    int r = raw(1012);
    switch (r) {
      case -1: return "";
      case 0: return "Intelligent";
      case 2: return "Eco";
      case 3: return "Hybrid";
      case 4: return "High demand";
      case 7: return "Vacation";
      case 8: return "Boost";
      default: return "Mode " + std::to_string(r);
    }
  }
  // The heater's own timers (n = 1 or 2), in the heater's own clock time: "10:01 to 16:04, on".
  // Blank until heard, or when the numbers can't be times.
  std::string timer(int n) const {
    const uint16_t first = n == 2 ? 1138 : 1134;     // on hour, on minute, off hour, off minute
    int t[4];
    for (int i = 0; i < 4; i++) {
      t[i] = raw(first + i);
      if (t[i] < 0 || t[i] > (i % 2 ? 59 : 23))
        return "";
    }
    const int enabled = raw(1133) >> (n == 2 ? 2 : 0) & 3;   // bit 0: "on" time used, bit 1: "off" time used
    static const char *const STATE[] = {"off", "only turns on", "only turns off", "on"};
    char b[40];
    snprintf(b, sizeof b, "%02d:%02d to %02d:%02d, %s", t[0], t[1], t[2], t[3], STATE[enabled]);
    return b;
  }
  std::string faults() const {
    static const struct { uint8_t bit; const char *name; } NAMES[] = {
        {0, "P04 air sensor"},    {1, "P01 bottom sensor"}, {2, "P02 top sensor"},
        {3, "P05 coil sensor"},   {4, "P07 suction sensor"}, {5, "P034 solar sensor"},
        {8, "E01 high pressure"}, {9, "E02 low pressure"},  {13, "E09 tank frost protection"}};
    int r = raw(2085);
    if (r < 0)
      return "";
    std::string s;
    for (const auto &f : NAMES) {
      if (r >> f.bit & 1) {
        s += (s.empty() ? "" : ", ") + std::string(f.name);
        r &= ~(1 << f.bit);
      }
    }
    if (r) {
      char b[24];
      snprintf(b, sizeof b, "unknown 0x%04X", r);
      s += (s.empty() ? "" : ", ") + std::string(b);
    }
    return s.empty() ? "None" : s;
  }

 private:
  // Registers are stored by address: 1001-1090, 1091-1180, 2001-2090.
  static int block_(uint16_t reg) {
    if (reg >= 1001 && reg <= 1180) return reg <= 1090 ? 0 : 1;
    if (reg >= 2001 && reg <= 2090) return 2;
    return -1;
  }
  static int slot_(uint16_t reg) { return reg >= 2001 ? 180 + reg - 2001 : reg - 1001; }

  bool live_() const { return seen_[2] && now_ - live_ms_ < STALE_MS; }

  // Length of the checksum-valid message starting at buf_[i], or 0.
  size_t frame_at_(size_t i) const {
    const uint8_t *f = buf_.data() + i;
    const size_t n = buf_.size() - i;
    auto good = [&](size_t len) {
      return n >= len && crc16(f, len - 2) == (f[len - 2] | f[len - 1] << 8);
    };
    if (n < 5)
      return 0;
    if (looks_like_push_(f, n) && good(9 + f[6]))
      return 9 + f[6];
    if (f[0] != 99)                                  // short ones only from/to the port's address
      return 0;
    if (f[1] == 3 && f[2] >= 2 && f[2] <= 250 && f[2] % 2 == 0 && good(5 + f[2]))
      return 5 + f[2];                               // answer to a read
    if ((f[1] == 3 || f[1] == 6 || f[1] == 0x10) && good(8))
      return 8;                                      // a read request, or a write being confirmed
    if ((f[1] & 0x80) && good(5))
      return 5;                                      // an error answer
    return 0;
  }
  // "write N registers" header: byte count must be twice the register count.
  static bool looks_like_push_(const uint8_t *f, size_t n) {
    return n >= 9 && f[1] == 0x10 && f[4] == 0 && f[5] >= 1 && f[5] <= 123 && f[6] == f[5] * 2;
  }

  void scan_(uint32_t now) {
    size_t done = 0;
    for (size_t i = 0; i + 5 <= buf_.size();) {
      size_t len = frame_at_(i);
      if (!len) {
        i++;
        continue;
      }
      size_t junk_end = i;                           // the heater sends eight FE bytes in front of each message: not junk
      while (junk_end > done && buf_[junk_end - 1] == 0xFE)
        junk_end--;
      discard_(done, junk_end);
      handle_(buf_.data() + i, len, now);
      done = i += len;
    }
    if (buf_.size() - done > MAX_FRAME) {            // keep only what a message could still need
      discard_(done, buf_.size() - MAX_FRAME);
      done = buf_.size() - MAX_FRAME;
    }
    buf_.erase(buf_.begin(), buf_.begin() + done);
  }

  void discard_(size_t from, size_t to) {
    if (from < to && !junk_goes_on_ && !junk_.empty())
      junk_ += ' ';                                  // a good message came in between
    for (size_t i = from; i < to; i++) {
      win_damaged_ += looks_like_push_(buf_.data() + i, buf_.size() - i);
      junk_bytes_++;
      if (junk_.size() < LOG_LINE)                   // room for one whole message
        junk_ += hex_(&buf_[i], 1);
    }
    junk_goes_on_ = junk_goes_on_ || from < to;
  }

  void handle_(const uint8_t *f, size_t len, uint32_t now) {
    frames_++;
    win_frames_++;
    now_ = now;
    junk_goes_on_ = false;
    const uint16_t start = f[2] << 8 | f[3];
    const int count = f[1] == 0x10 && len > 8 ? f[5] : 0;
    if (count < STATUS_MIN) {                        // not the heater reporting: an order, a reply, a question
      other_(f, len, now);
      return;
    }
    bool changed = false;
    std::string what;
    for (int i = 0; i < count; i++) {
      const uint16_t reg = start + i, val = f[7 + 2 * i] << 8 | f[8 + 2 * i];
      const int b = block_(reg);
      if (b < 0) {
        changed = changed || strange_ < 200;
        continue;
      }
      uint16_t &r = regs_[slot_(reg)];
      changed = changed || !seen_[b] || r != val;
      if (seen_[b] && r != val && (reg < 2019 || reg > 2028) && what.size() < LOG_LINE)     // those are temperatures
        what += (what.empty() ? "" : ", ") + std::to_string(reg) + ": " + std::to_string(r) + " to " + std::to_string(val);
      r = val;
    }
    if (!what.empty())
      say_("CHANGED " + what);                       // every one: the raw messages below can skip some
    const int b = block_(start);
    if (b >= 0) {
      if (b == 2) {
        for (int k = 0; k < 3; k++) {
          if (!live_())
            calm_[k] = {};                           // the old readings are from before a gap
          steady_(calm_[k], regs_[slot_(2019 + k)]);
        }
        live_ms_ = now;
      }
      seen_[b] = true;
    } else {
      strange_++;
    }
    // The raw message, when something in it changed: at most one per block per 10 s.
    uint32_t &last = raw_ms_[b < 0 ? 3 : b];
    if (changed && (last == 0 || now - last >= WINDOW_MS)) {
      last = now ? now : 1;
      say_message_("RAW ", f, len);
    }
  }

  // The same number stays up until two thirds of the last 100 seconds or so disagree with it. Then the middle one
  // of those readings shows. A real change, like a shower, doesn't wait: two readings in a row that are 2 degrees
  // or more to the same side show at once.
  struct Calm { std::vector<uint16_t> last; int shown = -1; };
  static void steady_(Calm &c, int r) {
    const int before = c.last.empty() ? r : c.last.back();
    if (c.last.size() >= STEADY_OF)
      c.last.erase(c.last.begin());
    c.last.push_back(r);
    if (c.shown < 0) {
      c.shown = r;
    } else if (std::min(r, before) >= c.shown + STEADY_JUMP || std::max(r, before) <= c.shown - STEADY_JUMP) {
      c.shown = r;
      c.last.erase(c.last.begin(), c.last.end() - std::min<size_t>(2, c.last.size()));
    } else if (std::count_if(c.last.begin(), c.last.end(), [&](int x) { return x != c.shown; }) >= STEADY_NEED) {
      std::vector<uint16_t> v = c.last;
      std::nth_element(v.begin(), v.begin() + v.size() / 2, v.end());
      c.shown = v[v.size() / 2];
    }
  }

  // Orders, replies and questions: this is what shows the maker's dongle at work, so all of it is logged,
  // just not the same thing over and over. An order and the heater's echo of it are the same bytes, so
  // up to four in 10 seconds. The dongle's "got it" to every status message: once every 10 minutes.
  void other_(const uint8_t *f, size_t len, uint32_t now) {
    uint32_t key = 2166136261u;                      // FNV-1a
    for (size_t i = 0; i < len; i++)
      key = (key ^ f[i]) * 16777619u;
    const bool got_it = f[1] == 0x10 && len == 8 && (f[4] << 8 | f[5]) >= STATUS_MIN;
    Other *o = &others_[0];
    for (auto &x : others_) {
      if (x.count && x.key == key) {
        o = &x;
        break;
      }
      if (!x.count || (o->count && now - x.since > now - o->since))
        o = &x;                                      // an unused one, or the oldest
    }
    if (!o->count || o->key != key || now - o->since >= (got_it ? 600000u : 10000u))
      *o = {key, now, 0};
    if (o->count < 1000)
      o->count++;
    if (o->count <= (got_it ? 1 : 4))
      say_message_("OTHER ", f, len, describe_(f, len));
  }

  // In words, to read along with: "write 5000 = 1".
  static std::string describe_(const uint8_t *f, size_t len) {
    auto num = [f](size_t i) { return std::to_string(f[i] << 8 | f[i + 1]); };
    if (f[1] & 0x80)
      return "refused, code " + std::to_string(f[2]);
    if (f[1] == 6)
      return "write " + num(2) + " = " + num(4);
    if (len == 8)
      return (f[1] == 3 ? "read from " : "got it: from ") + num(2) + ", " + num(4) + (f[5] == 1 ? " number" : " numbers");
    std::string s = f[1] == 3 ? "answer =" : "write from " + num(2) + " =";
    int n = 0;
    for (size_t i = f[1] == 3 ? 3 : 7; i + 3 < len; i += 2) {
      if (++n > 16)
        return s + " ...";
      s += " " + num(i);
    }
    return s;
  }

  // A message longer than a log line goes over two or more: the later ones start with "...".
  void say_message_(const char *what, const uint8_t *f, size_t len, const std::string &words = "") {
    if (!words.empty())
      say_(what + words);
    for (size_t at = 0; at < len; at += LOG_LINE / 2)
      say_(std::string(what) + (at ? "..." : "") + hex_(f + at, std::min(len - at, LOG_LINE / 2)));
  }

  void record_(const uint8_t *d, size_t n, uint32_t now) {
    if (!n)
      return;
    if (now - heard_ms_ >= PAUSE_MS && heard_.size() < HEARD_MAX)
      pauses_.push_back({heard_.size(), now - heard_ms_});
    heard_ms_ = now;
    heard_.insert(heard_.end(), d, d + std::min(n, HEARD_MAX - heard_.size()));
  }
  // "HEARD +812ms 6310...": the silence before each message, then its bytes. A long message goes on
  // in the next line, which then starts without a "+".
  void say_heard_() {
    std::string line;
    auto flush = [&] {
      if (!line.empty())
        say_("HEARD" + line);
      line.clear();
    };
    for (size_t i = 0, p = 0; i < heard_.size(); i++) {
      if (p < pauses_.size() && pauses_[p].at == i) {
        const size_t end = p + 1 < pauses_.size() ? pauses_[p + 1].at : heard_.size();
        if (line.size() + 2 * (end - i) > LOG_LINE - 16)
          flush();
        line += " +" + std::to_string(pauses_[p++].ms) + "ms ";
      } else if (line.empty() || line.size() + 2 > LOG_LINE) {
        flush();
        line = " ";
      }
      line += hex_(&heard_[i], 1);
    }
    flush();
  }

  Verdict judge_() const {
    if (win_frames_)
      return Verdict::GOOD;
    const bool rests_high = win_high_ * 2 >= win_samples_;
    if (win_bytes_ < 3)
      return rests_high ? Verdict::QUIET : Verdict::STUCK_LOW;
    // Backwards wiring turns the messages' many 0x00 bytes into 0xFF and leaves the line resting low.
    if (!rests_high || win_ff_ * 2 > win_bytes_)
      return Verdict::SWAPPED;
    return Verdict::GARBLED;
  }

  std::string status_text_() const {
    char b[96];
    switch (verdict_) {
      case Verdict::GOOD:
        snprintf(b, sizeof b, "Good: %u message%s in 10 s", (unsigned) win_frames_, win_frames_ == 1 ? "" : "s");
        if (win_damaged_)
          snprintf(b + strlen(b), sizeof b - strlen(b), ", %u damaged", (unsigned) win_damaged_);
        return b;
      case Verdict::QUIET: return "Quiet: nothing heard";
      case Verdict::SWAPPED: return "Swapped: yellow and white are the wrong way round";
      case Verdict::STUCK_LOW: return "Stuck low: swap yellow and white, or check the module";
      case Verdict::GARBLED: return "Garbled: data, but no good messages";
      default: return "Starting";
    }
  }

  std::string summary_() const {
    char b[256];
    switch (verdict_) {
      case Verdict::GOOD: {
        auto t = [&](uint16_t reg) {
          char s[12];
          const float v = temp(reg);
          if (std::isnan(v)) return std::string("?");
          snprintf(s, sizeof s, "%.1f", v);
          return std::string(s);
        };
        auto yn = [](int v) { return v < 0 ? "?" : v ? "on" : "off"; };
        const std::string m = mode(), fl = faults();
        snprintf(b, sizeof b,
                 "%s. Tank top %s, bottom %s, air %s | setpoint %s, power %s, mode %s | heat pump %s, booster %s | faults: %s",
                 status_.c_str(), t(2021).c_str(), t(2020).c_str(), t(2019).c_str(), t(1104).c_str(), yn(raw(1011)),
                 m.empty() ? "?" : m.c_str(), yn(flag(2050, 8)), yn(flag(2050, 9)), fl.empty() ? "?" : fl.c_str());
        return b;
      }
      case Verdict::QUIET:
        return "QUIET. Nothing heard for 10 s. Is the heater on, and are yellow, white and black pushed right on?";
      case Verdict::SWAPPED:
        return "SWAPPED. Data is arriving backwards. Heater off, swap yellow and white at the module, try again.";
      case Verdict::STUCK_LOW:
        return "STUCK LOW. No data and the line sits at 0 V. Swap yellow and white. No change? Check the module has 5 V "
               "and the RO wire.";
      default:
        snprintf(b, sizeof b,
                 "GARBLED. %u bytes but no message we know (%u damaged). Check the black wire, the 10k resistors and the "
                 "module's joints. Still the same? This heater may talk differently. Save 10 minutes of the log, it holds a recording.",
                 (unsigned) win_bytes_, (unsigned) win_damaged_);
        return b;
    }
  }

  static std::string hex_(const uint8_t *d, size_t n) {
    static const char D[] = "0123456789ABCDEF";
    std::string s;
    s.reserve(n * 2);
    for (size_t i = 0; i < n; i++) {
      s += D[d[i] >> 4];
      s += D[d[i] & 15];
    }
    return s;
  }
  void say_(std::string s) {
    if (lines_.size() < 24)
      lines_.push_back(std::move(s));
  }

  struct Pause { size_t at; uint32_t ms; };
  struct Other { uint32_t key, since; int count; };
  std::vector<uint8_t> buf_, heard_;
  std::string junk_;
  size_t junk_bytes_{0};
  bool junk_goes_on_{false};
  Other others_[16]{};
  std::vector<Pause> pauses_;
  std::deque<std::string> lines_;
  std::string status_{"Starting"};
  Verdict verdict_{Verdict::STARTING};
  uint16_t regs_[270]{};
  Calm calm_[3];                                     // 2019, 2020 and 2021, for steady()
  bool seen_[3]{}, started_{false};
  uint32_t raw_ms_[4]{}, live_ms_{0}, now_{0}, frames_{0}, strange_{0}, heard_ms_{0}, junk_lines_{0};
  uint32_t win_start_{0}, win_bytes_{0}, win_ff_{0}, win_frames_{0}, win_damaged_{0}, win_samples_{0}, win_high_{0};
};

// For the desk only: a made-up message in the heater's format, with values that can't be mistaken for the real tank
// (top 44, bottom 33, setpoint 55, Eco).
//   which: 0 = live readings (2001), 1 = settings (1001), 2 = settings (1091)
// Addressed to 200, NOT 99, on purpose: the heater also accepts writes at 99, so a message like this could overwrite its
// settings if the desk setup were ever connected to it by mistake.
static constexpr uint8_t PRETEND_ADDRESS = 200;
inline std::vector<uint8_t> pretend(int which) {
  const uint16_t start = which == 0 ? 2001 : which == 1 ? 1001 : 1091;
  std::vector<uint8_t> f(189, 0);
  f[0] = PRETEND_ADDRESS, f[1] = 0x10, f[2] = start >> 8, f[3] = start & 0xFF, f[5] = 90, f[6] = 180;
  auto set = [&](uint16_t reg, uint16_t v) {
    f[7 + 2 * (reg - start)] = v >> 8;
    f[8 + 2 * (reg - start)] = v & 0xFF;
  };
  auto celsius = [](int c) { return uint16_t(c * 2 + 60); };
  if (which == 0) {
    set(2019, celsius(22)), set(2020, celsius(33)), set(2021, celsius(44));
    set(2022, celsius(11)), set(2023, celsius(12)), set(2025, celsius(44));
    set(2050, 1 << 8);                               // heat pump running
  } else if (which == 1) {
    set(1011, 1), set(1012, 2), set(1013, 2);        // on, Eco
  } else {
    set(1104, celsius(55));                          // setpoint
  }
  const uint16_t c = crc16(f.data(), 187);
  f[187] = c & 0xFF, f[188] = c >> 8;
  return f;
}

}  // namespace hws

#if defined(USE_ESP32) || defined(USE_HOST)           // inside ESPHome. "Host" is tests/end_to_end.py
#ifdef USE_ESP32
#include "driver/gpio.h"
#endif
#include "esphome/components/uart/uart_component.h"
#include "esphome/core/hal.h"
#include "esphome/core/log.h"

namespace hws {

inline Listener bus;

// Run every 10 ms from the yaml: read what has arrived, log, never write.
inline void poll(esphome::uart::UARTComponent *port, [[maybe_unused]] int rx_gpio) {
#ifdef USE_ESP32
  const gpio_num_t pin = static_cast<gpio_num_t>(rx_gpio);
  static bool ready = false;
  if (!ready) {   // the 10k / 20k divider sets the level; a leftover pull-up would hide a loose RO wire
    gpio_set_pull_mode(pin, GPIO_FLOATING);
    ready = true;
  }
  bus.sample(gpio_get_level(pin) != 0);
#else
  bus.sample(true);                                  // a pretend serial line has no pin to look at
#endif
  uint8_t chunk[64];
  const uint32_t now = esphome::millis();
  while (size_t n = std::min<size_t>(port->available(), sizeof(chunk))) {
    if (!port->read_array(chunk, n))
      break;
    bus.feed(chunk, n, now);
  }
  bus.tick(now);
  std::string line;
  if (bus.next_line(line))                           // one per call, so a recording can't swamp the Wi-Fi
    ESP_LOGI("heater", "%s", line.c_str());
}

}  // namespace hws
#endif
