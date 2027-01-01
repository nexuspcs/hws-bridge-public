// Tests for hws_listen.h, run on a computer: tests/run.sh
//
// Simulates the RS485 line bit by bit, including yellow and white swapped, a lead that has come off and a module without
// power, and checks what the listener says about each.
//
// Got a recording from another heater? Put each message in a file of its own, as hex, and name the files on the command
// line. Every one of them must decode.
//
//   g++ -std=c++20 -Ifirmware tests/test_listen.cpp -o /tmp/test_listen && /tmp/test_listen my-heater/*.hex
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <iterator>
#include <random>
#include <sstream>

#include "hws_listen.h"

using namespace hws;
static int failures = 0;
#define CHECK(x) \
  do { \
    if (!(x)) { \
      failures++; \
      std::cout << "FAIL line " << __LINE__ << ": " #x "\n"; \
    } \
  } while (0)

using Bytes = std::vector<uint8_t>;
struct Burst { double at_ms; Bytes data; };

// The RX pin over time, one sample per 1/16 bit at 9600 baud. Idle = high.
static std::vector<uint8_t> line_of(const std::vector<Burst> &bursts, double total_ms, bool swapped) {
  const double per_ms = 9.6 * 16;
  std::vector<uint8_t> s(size_t(total_ms * per_ms), 1);
  for (const auto &b : bursts) {
    size_t p = size_t(b.at_ms * per_ms);
    auto put = [&](int bit) { for (int k = 0; k < 16 && p < s.size(); k++) s[p++] = bit; };
    for (uint8_t v : b.data) {
      put(0);
      for (int i = 0; i < 8; i++) put(v >> i & 1);
      put(1);
    }
  }
  if (swapped)
    for (auto &x : s) x = !x;
  return s;
}

// A plain UART receiver plus the firmware's 16 ms loop.
static void run(Listener &l, const std::vector<uint8_t> &s, uint32_t t0 = 1000) {
  const double per_ms = 9.6 * 16;
  Bytes fifo;
  double next_loop = 0;
  size_t busy = 0;
  for (size_t i = 1; i < s.size(); i++) {
    if (i >= busy && s[i - 1] && !s[i] && i + 160 < s.size() && !s[i + 8]) {
      uint8_t v = 0;
      for (int k = 0; k < 8; k++) v |= s[i + 24 + 16 * k] << k;
      fifo.push_back(v);                       // the ESP32 keeps bytes with a bad stop bit too
      busy = i + 152;
    }
    if (i / per_ms >= next_loop) {
      const uint32_t now = t0 + uint32_t(i / per_ms);
      l.sample(s[i]);
      if (!fifo.empty()) l.feed(fifo.data(), fifo.size(), now), fifo.clear();
      l.tick(now);
      next_loop += 16;
    }
  }
}

static std::vector<Burst> heater(double every_ms, double total_ms, double gap_ms = 0) {
  std::vector<Burst> out;
  static const int ORDER[] = {0, 1, 0, 2};
  int k = 0;
  for (double t = 50; t + 220 < total_ms; t += every_ms, k++) {
    Bytes f = pretend(ORDER[k % 4]);
    if (gap_ms > 0) {                          // a pause inside the message, as one owner reported
      out.push_back({t, Bytes(f.begin(), f.begin() + 120)});
      out.push_back({t + 125 + gap_ms, Bytes(f.begin() + 120, f.end())});
    } else {
      out.push_back({t, f});
    }
  }
  return out;
}

// A status message to address 99 with every number 0, and its checksum still missing.
static Bytes empty_status(uint16_t start) {
  Bytes f(187);
  f[0] = 99, f[1] = 16, f[2] = start >> 8, f[3] = start & 0xFF, f[5] = 90, f[6] = 180;
  return f;
}

static std::string last_line(Listener &l, bool print) {
  std::string s, last;
  while (l.next_line(s)) {
    if (print) std::cout << "    " << (s.size() > 170 ? s.substr(0, 170) + "..." : s) << "\n";
    if (s.compare(0, 4, "RAW ") && s.compare(0, 5, "JUNK ") && s.compare(0, 6, "OTHER ") && s.compare(0, 6, "HEARD ")) last = s;
  }
  return last;
}

static std::string hex(const Bytes &b) {
  std::string s;
  char t[3];
  for (uint8_t v : b) snprintf(t, sizeof t, "%02X", v), s += t;
  return s;
}

// The recording as it appears in the log: every byte heard, pauses left out. Checks line lengths too.
struct Recording { std::string bytes; int lines = 0, pauses = 0, junk = 0; };
static Recording recording(Listener &l, bool print = false) {
  Recording r;
  std::string s;
  while (l.next_line(s)) {
    CHECK(s.size() <= 460);                    // ESPHome cuts a line at 512, its own prefix included
    if (!s.compare(0, 5, "JUNK ")) r.junk++;
    if (s.compare(0, 6, "HEARD ")) continue;
    if (print && r.lines < 4) std::cout << "    " << s.substr(0, 110) << (s.size() > 110 ? "..." : "") << "\n";
    r.lines++;
    std::istringstream words(s.substr(6));
    for (std::string w; words >> w;) {
      if (w[0] == '+') r.pauses++;
      else r.bytes += w;
    }
  }
  return r;
}

// A made-up message with some registers set.
static Bytes with(int which, std::initializer_list<std::pair<int, int>> v) {
  Bytes f = pretend(which);
  const int start = f[2] << 8 | f[3];
  for (auto [reg, x] : v) f[7 + 2 * (reg - start)] = x >> 8, f[8 + 2 * (reg - start)] = x & 0xFF;
  const uint16_t c = crc16(f.data(), 187);
  f[187] = c & 0xFF, f[188] = c >> 8;
  return f;
}

int main(int argc, char **argv) {
  // Two published known-good messages: a read of register 2019 and its answer.
  const Bytes req{0x63, 0x03, 0x07, 0xE3, 0x00, 0x01, 0x7C, 0xCA}, ans{0x63, 0x03, 0x02, 0x00, 0x61, 0x80, 0x64};
  CHECK(crc16(req.data(), 6) == 0xCA7C);
  CHECK(crc16(ans.data(), 5) == 0x6480);

  for (int which : {0, 1, 2}) CHECK(pretend(which)[0] != 99 && pretend(which)[0] != 0);  // must never write to the heater
  {
    std::cout << "the message in docs/images/one-message.svg\n";
    Bytes f = empty_status(2001);
    f[44] = 0x6C, f[46] = 0xAA, f[48] = 0xB1, f[50] = 0x60;
    f.push_back(0x24), f.push_back(0xFC);
    Listener l;
    l.feed(f.data(), f.size(), 1000);
    CHECK(l.good_messages() == 1 && l.temp(2019) == 24.0f && l.temp(2020) == 55.0f && l.temp(2021) == 58.5f);
    f[48]++;                                   // one wrong number, and the checksum throws it away
    Listener other;
    other.feed(f.data(), f.size(), 1000);
    CHECK(other.good_messages() == 0);
  }

  for (double every : {500.0, 650.0, 2700.0}) {
    std::cout << "wired right, one message every " << every << " ms\n";
    Listener l;
    run(l, line_of(heater(every, 21000), 21000, false));
    const std::string s = last_line(l, every == 500.0);
    CHECK(l.verdict() == Verdict::GOOD);
    CHECK(l.temp(2021) == 44.0f && l.temp(2020) == 33.0f && l.temp(2019) == 22.0f && l.temp(1104) == 55.0f);
    CHECK(l.raw(1011) == 1 && l.mode() == "Eco" && l.flag(2050, 8) == 1 && l.flag(2050, 9) == 0 && l.faults() == "None");
    CHECK(s.find("Tank top 44.0, bottom 33.0, air 22.0 | setpoint 55.0, power on, mode Eco") != std::string::npos);
    CHECK(s.find("damaged") == std::string::npos);
  }
  for (double every : {500.0, 650.0, 2700.0}) {
    std::cout << "yellow and white swapped, one message every " << every << " ms\n";
    Listener l;
    run(l, line_of(heater(every, 21000), 21000, true));
    last_line(l, every == 500.0);
    CHECK(l.verdict() == Verdict::SWAPPED && l.good_messages() == 0);
    CHECK(std::isnan(l.temp(2021)) && l.flag(2050, 8) == -1 && l.mode().empty());
  }
  {
    std::cout << "a pause inside each message\n";
    Listener l;
    run(l, line_of(heater(500, 21000, 12), 21000, false));
    CHECK(l.verdict() == Verdict::GOOD && l.temp(2021) == 44.0f);
    CHECK(last_line(l, false).find("damaged") == std::string::npos);
  }
  {
    std::cout << "connected but nothing sent (or a lead off)\n";
    Listener l;
    run(l, line_of({}, 11000, false));
    last_line(l, true);
    CHECK(l.verdict() == Verdict::QUIET);
  }
  {
    std::cout << "quiet apart from stray FE bytes, which other owners saw\n";
    Listener l;
    run(l, line_of({{100, {0xFE}}, {5000, {0xFE}}}, 11000, false));
    CHECK(l.verdict() == Verdict::QUIET);
  }
  {
    std::cout << "line stuck low (swapped with nothing sent, no 5 V, or RO wire off)\n";
    Listener l;
    run(l, line_of({}, 11000, true));
    last_line(l, true);
    CHECK(l.verdict() == Verdict::STUCK_LOW);
  }
  {
    std::cout << "bad contact: 1 bit in 200 flipped\n";
    std::mt19937 rng(1);
    auto h = heater(500, 21000);
    for (auto &b : h) for (auto &v : b.data) for (int k = 0; k < 8; k++) if (rng() % 200 == 0) v ^= 1 << k;
    Listener l;
    run(l, line_of(h, 21000, false));
    last_line(l, true);
    CHECK(l.verdict() == Verdict::GARBLED);
  }
  {
    std::cout << "a format we don't know: the log holds every message, whole\n";
    std::vector<Burst> h;
    Bytes all;
    static const int LENGTH[] = {189, 40, 8, 300};
    for (int k = 0; 100 + k * 900 < 20000; k++) {
      Bytes f{0xAA, 0x55, uint8_t(k)};
      while (int(f.size()) < LENGTH[k % 4]) f.push_back(uint8_t(f.size() * 7 + k));
      h.push_back({100.0 + k * 900, f});
      all.insert(all.end(), f.begin(), f.end());
    }
    Listener l;
    run(l, line_of(h, 21000, false));
    CHECK(l.verdict() == Verdict::GARBLED && l.good_messages() == 0);
    const Recording r = recording(l, true);
    CHECK(r.bytes == hex(all) && r.pauses == int(h.size()));
  }
  {
    std::cout << "the same, talking non-stop: the first 2048 bytes of each window, and the log copes\n";
    std::mt19937 rng(3);
    Bytes all(9000);
    for (auto &v : all) v = rng() | 0x11;      // with no pauses, half zeros would look like swapped wires
    Listener l;
    run(l, line_of({{50, all}}, 10100, false));
    CHECK(l.verdict() == Verdict::GARBLED);
    const Recording r = recording(l);
    CHECK(r.bytes == hex(Bytes(all.begin(), all.begin() + 2048)) && r.pauses == 1 && r.lines <= 12);
  }
  {
    std::cout << "single bytes, one at a time\n";
    Listener l;
    l.tick(0);
    for (uint32_t t = 40; t < 10000; t += 40) { const uint8_t b = t; l.feed(&b, 1, t); }
    l.tick(10001);
    const Recording r = recording(l);
    CHECK(l.verdict() == Verdict::GARBLED && r.pauses == 249 && r.lines < 24);
  }
  {
    std::cout << "good messages with something else in between: kept 200 times, then left out\n";
    Bytes odd(40);
    for (size_t i = 0; i < odd.size(); i++) odd[i] = 0xA0 + i;
    Listener l;
    l.tick(0);
    int junk = 0;
    bool whole = true;
    for (uint32_t w = 0; w < 210; w++) {
      const Bytes good = pretend(0);
      for (int k = 0; k < 4; k++) l.feed(good.data(), good.size(), w * 10000 + 1000 + k * 500);
      l.feed(odd.data(), odd.size(), w * 10000 + 4000);
      for (int k = 0; k < 4; k++) l.feed(good.data(), good.size(), w * 10000 + 5000 + k * 500);
      l.tick(w * 10000 + 10001);
      CHECK(l.verdict() == Verdict::GOOD);
      std::string s;
      while (l.next_line(s)) {
        CHECK(s.compare(0, 6, "HEARD "));
        if (!s.compare(0, 5, "JUNK ")) junk++, whole = whole && s == "JUNK " + hex(odd);
      }
    }
    CHECK(junk == 200 && whole);
  }
  {
    std::cout << "two strangers either side of a good message stay apart in the log\n";
    const Bytes a(12, 0xA1), b(9, 0xB2), good = pretend(0);
    Listener l;
    l.tick(0);
    l.feed(good.data(), good.size(), 1000);
    l.feed(a.data(), a.size(), 2000);
    l.feed(good.data(), good.size(), 3000);
    l.feed(b.data(), b.size(), 4000);
    l.feed(good.data(), good.size(), 5000);
    l.tick(10001);
    std::string s, junk;
    while (l.next_line(s)) if (!s.compare(0, 5, "JUNK ")) junk = s;
    CHECK(junk == "JUNK " + hex(a) + " " + hex(b));
  }
  {
    std::cout << "half an hour with the maker's dongle answering everything: every button press is logged\n";
    auto sealed = [](Bytes f) { const uint16_t c = crc16(f.data(), f.size()); f.push_back(c); f.push_back(c >> 8); return f; };
    auto status = [&](uint16_t start, int value) {      // the last register of the settings, 1090, is the one to watch
      Bytes f = empty_status(start);
      if (start == 1001) f[7 + 2 * 89 + 1] = value;
      return sealed(f);
    };
    // A press, and the words it should give in the log. Made-up ones: 5000 doesn't exist, and 1090 isn't one this code reads.
    const std::vector<std::pair<Bytes, std::string>> press{
        {sealed({99, 6, 4, 0x42, 0, 7}), "OTHER write 1090 = 7"},
        {sealed({99, 6, 0x13, 0x88, 0, 1}), "OTHER write 5000 = 1"},
        {sealed({99, 16, 0x13, 0x88, 0, 1, 2, 0, 1}), "OTHER write from 5000 = 1"},
        {sealed({99, 16, 0x13, 0x88, 0, 4, 8, 0, 10, 0, 1, 0, 16, 0, 5}), "OTHER write from 5000 = 10 1 16 5"},
        {sealed({99, 3, 0x13, 0x88, 0, 9}), "OTHER read from 5000, 9 numbers"},
        {sealed({99, 3, 4, 0, 10, 0, 1}), "OTHER answer = 10 1"},
        {sealed({99, 0x86, 2}), "OTHER refused, code 2"}};
    static const uint16_t ORDER[] = {2001, 1001, 2001, 1091};
    Listener l;
    l.tick(0);
    int others = 0, k = 0, value = 1, wrong = 0;
    std::vector<int> found(press.size() * 3), sent(press.size() * 3);
    size_t next = 0, waiting = SIZE_MAX;
    std::string s;
    auto put = [&](const Bytes &f, uint32_t t) {
      l.feed(f.data(), f.size(), t);
      l.tick(t);
      while (l.next_line(s)) {
        CHECK(s.size() <= 460);
        others += !s.compare(0, 6, "OTHER ");
        if (waiting != SIZE_MAX && s == press[waiting % press.size()].second) found[waiting]++;
      }
    };
    for (uint32_t t = 0; t < 1800000; t += 700, k++) {
      const uint16_t b = ORDER[k % 4];
      put(status(b, value), t);
      put(sealed({99, 16, uint8_t(b >> 8), uint8_t(b), 0, 90}), t + 215);            // the dongle's "got it"
      if (k > 850 && k % 60 == 1 && next < found.size()) {
        waiting = next++;
        const int before = l.raw(1090);
        put(press[waiting % press.size()].first, t + 300);
        put(press[waiting % press.size()].first, t + 330);                           // the heater's echo
        sent[waiting] = 2;
        wrong += l.raw(1090) != before;                                              // an order isn't a reading
        waiting = SIZE_MAX;
        if (next == 1) value = 7;                                                    // the heater obeys
      }
    }
    CHECK(next == found.size() && found == sent && wrong == 0 && l.raw(1090) == 7);
    std::cout << "    " << next << " presses, all logged with their echoes; " << others << " OTHER lines in all\n";
    CHECK(others < 200);
  }
  {
    std::cout << "messages too long for one log line are split, nothing lost\n";
    Bytes f{99, 16, 0x0B, 0xB9, 0, 123, 246};
    while (f.size() < 253) f.push_back(f.size());
    const uint16_t c = crc16(f.data(), f.size());
    f.push_back(c), f.push_back(c >> 8);
    Listener l;
    l.tick(0);
    l.feed(f.data(), f.size(), 1000);
    std::string s, all;
    while (l.next_line(s)) {
      CHECK(s.size() <= 460 && !s.compare(0, 4, "RAW "));
      all += s.substr(s.compare(4, 3, "...") ? 4 : 7);
    }
    CHECK(all == hex(f));
  }
  {
    std::cout << "nothing extra in the log when all is well, quiet or swapped\n";
    Listener good, quiet, swapped;
    run(good, line_of(heater(500, 21000), 21000, false));
    run(quiet, line_of({{100, {0xFE}}}, 11000, false));
    run(swapped, line_of(heater(500, 21000), 21000, true));
    const Recording a = recording(good), b = recording(quiet), c = recording(swapped);
    CHECK(a.lines == 0 && a.junk == 0 && b.lines == 0 && b.junk == 0 && c.lines == 0);
  }
  {
    std::cout << "one message in four damaged\n";
    auto h = heater(500, 21000);
    for (size_t i = 0; i < h.size(); i += 4) h[i].data[50] ^= 0x10;
    Listener l;
    run(l, line_of(h, 21000, false));
    CHECK(last_line(l, true).find("5 damaged") != std::string::npos && l.verdict() == Verdict::GOOD);
  }
  {
    std::cout << "readings go blank when the heater stops talking\n";
    Listener l;
    run(l, line_of(heater(500, 21000), 21000, false));
    CHECK(l.temp(2021) == 44.0f);
    run(l, line_of({}, 115000, false), 22000);
    CHECK(l.temp(2021) == 44.0f);
    run(l, line_of({}, 40000, false), 137000);
    CHECK(std::isnan(l.temp(2021)) && l.raw(1011) == -1 && l.faults().empty() && l.verdict() == Verdict::QUIET);
  }
  {
    std::cout << "the heater's own timers\n";
    auto with = [](std::initializer_list<int> v) {   // registers 1133-1141
      Bytes f = pretend(2);
      int reg = 1133;
      for (int x : v) {
        f[7 + 2 * (reg - 1091)] = x >> 8;
        f[8 + 2 * (reg - 1091)] = x & 0xFF;
        reg++;
      }
      const uint16_t c = crc16(f.data(), 187);
      f[187] = c & 0xFF, f[188] = c >> 8;
      return f;
    };
    Listener l;
    CHECK(l.timer(1).empty() && l.timer(2).empty());
    const Bytes live = pretend(0);
    l.feed(live.data(), live.size(), 1000);
    CHECK(l.timer(1).empty());                       // settings not heard yet
    // timer 1 on, timer 2 off
    Bytes f = with({3, 9, 15, 15, 45, 21, 30, 1, 20});
    l.feed(f.data(), f.size(), 2000);
    std::cout << "    " << l.timer(1) << " | " << l.timer(2) << "\n";
    CHECK(l.timer(1) == "09:15 to 15:45, on" && l.timer(2) == "21:30 to 01:20, off");
    f = with({0b1001, 0, 0, 23, 59, 7, 30, 9, 0});   // half-enabled timers
    l.feed(f.data(), f.size(), 3000);
    CHECK(l.timer(1) == "00:00 to 23:59, only turns on" && l.timer(2) == "07:30 to 09:00, only turns off");
    f = with({15, 24, 0, 15, 45, 21, 60, 1, 20});      // not times: show nothing, never a guess
    l.feed(f.data(), f.size(), 4000);
    CHECK(l.timer(1).empty() && l.timer(2).empty());
  }
  {
    std::cout << "every setting that changes is logged, even two within 10 seconds; temperatures aren't\n";
    Listener l;
    std::string s, all;
    uint32_t t = 1000;
    for (const Bytes &f : {with(2, {{1133, 3}}), with(0, {}), with(2, {{1133, 0}, {1135, 7}}), with(2, {{1133, 3}, {1135, 7}}),
                           with(0, {{2020, 126}, {2021, 150}}), with(0, {{2020, 126}, {2021, 150}, {2050, 768}})})
      l.feed(f.data(), f.size(), t += 2000);
    while (l.next_line(s))
      if (s.rfind("CHANGED", 0) == 0) all += s + "|";
    std::cout << "    " << all << "\n";
    CHECK(all == "CHANGED 1133: 3 to 0, 1135: 0 to 7|CHANGED 1133: 0 to 3|CHANGED 2050: 256 to 768|");
  }
  {
    std::cout << "the heater's eight FE bytes in front of each message are not junk, damaged messages still are\n";
    const Bytes fe(8, 0xFE), live = with(0, {}), order = {0x63, 0x10, 0x13, 0x88, 0x00, 0x01, 0x02, 0x00, 0x00, 0x30};       // cut off
    auto junk = [&](const std::vector<Bytes> &parts) {
      Listener l;
      l.tick(0);
      uint32_t t = 100;
      for (const Bytes &b : parts) l.feed(b.data(), b.size(), t += 300);
      l.tick(10001);
      CHECK(l.verdict() == Verdict::GOOD);
      std::string s, all;
      while (l.next_line(s)) if (!s.compare(0, 5, "JUNK ")) all += s;
      return all;
    };
    CHECK(junk({fe, live, fe, live, fe, live, fe, live}) == "");
    CHECK(junk({fe, live, fe, order, fe, live}) == "JUNK " + hex(fe) + hex(order));
    CHECK(junk({order, fe, live, order, fe, live}) == "JUNK " + hex(order) + " " + hex(order));
    Bytes cut(live.begin(), live.begin() + 100);
    CHECK(junk({fe, cut, fe, live, fe, live}) == "JUNK " + hex(fe) + hex(cut));
  }
  {
    std::cout << "steady temperatures: no flicker, but a shower shows quickly\n";
    Listener l;
    uint32_t t = 1000;
    auto hear = [&](int top, int bottom = 183) {
      const Bytes f = with(0, {{2019, 124}, {2020, uint16_t(bottom)}, {2021, uint16_t(top)}});
      l.feed(f.data(), f.size(), t += 6700);
      return l.steady(2021);
    };
    CHECK(std::isnan(l.steady(2021)));
    CHECK(hear(188) == 64.0f && l.steady(2020) == 61.5f && l.steady(2019) == 32.0f);          // the first one counts at once
    // The way a real heater's number flickers while its own panel stands still at 62.5.
    int raw = 0, shown = 0, last_raw = 188;
    float last = 64.0f;
    for (int v : {188, 188, 185, 188, 185, 185, 188, 185, 188, 188, 188, 185, 185, 188, 185, 185, 185, 188, 185, 185, 185, 185, 185}) {
      raw += v != last_raw, last_raw = v;
      const float now = hear(v);
      shown += now != last, last = now;
    }
    std::cout << "    a few minutes: the heater's number changed " << raw << " times, ours " << shown << ", and ends at " << last << "\n";
    CHECK(raw == 11 && shown <= 1 && last == 62.5f);
    // The worst there is: an hour of coin tosses between the two.
    std::mt19937 rng(3);
    raw = shown = 0, last_raw = 185;
    for (int i = 0; i < 537; i++) {
      const int v = rng() % 2 ? 185 : 188;
      raw += v != last_raw, last_raw = v;
      const float now = hear(v);
      shown += now != last, last = now;
    }
    std::cout << "    an hour of coin tosses: the heater's number changes " << raw << " times, ours " << shown << "\n";
    CHECK(shown * 10 <= raw);
    for (int i = 0; i < 20; i++) hear(185);
    // A shower: 62.5 down to 51 in under two minutes.
    float behind = 0;
    int late = 0;
    for (int v : {185, 183, 180, 177, 175, 173, 171, 169, 168, 167, 166, 165, 164, 163, 162, 162, 162, 162, 162, 162, 162, 162, 162, 162, 162, 162}) {
      const float off = std::fabs(hear(v) - (v - 60) * 0.5f);
      behind = std::max(behind, off), late += off > 0;
    }
    std::cout << "    shower: at most " << behind << " degrees behind, and right again at the end: " << l.steady(2021) << "\n";
    CHECK(behind <= 3.5f && l.steady(2021) == 51.0f);
    // One step up and it stays there: shown within 80 seconds.
    int wait = 0;
    while (hear(164) != 52.0f && wait < 50) wait++;
    CHECK(wait <= 11);
    for (int i = 0; i < 15; i++) hear(162);
    CHECK(l.steady(2021) == 51.0f);
    // One wild number on its own never shows.
    CHECK(hear(120) == 51.0f && hear(162) == 51.0f && hear(240) == 51.0f && hear(162) == 51.0f && hear(0) == 51.0f && hear(162) == 51.0f);
    // Nothing heard for two minutes: blank, and afterwards the old readings don't count.
    l.tick(t += Listener::STALE_MS);
    l.tick(t += 10001);
    CHECK(std::isnan(l.steady(2021)) && std::isnan(l.temp(2021)));
    CHECK(hear(180) == 60.0f && hear(180) == 60.0f);
    // No such sensor: blank, like temp().
    Listener none;
    const Bytes f = with(0, {{2021, 0}});
    for (int i = 1; i < 20; i++) none.feed(f.data(), f.size(), 5000 * i);
    CHECK(std::isnan(none.steady(2021)) && std::isnan(none.steady(2085)));
  }
  {
    std::cout << "other traffic is kept, random noise never decodes\n";
    Listener l;
    Bytes mix = req;
    mix.insert(mix.end(), ans.begin(), ans.end());
    l.feed(mix.data(), mix.size(), 1);
    CHECK(l.good_messages() == 2);
    Listener r;
    std::mt19937 rng(7);
    for (int i = 0; i < 200000; i++) { uint8_t b = rng(); r.feed(&b, 1, i / 10); }
    std::cout << "    " << r.good_messages() << " false messages in 200 kB of noise\n";
    CHECK(r.good_messages() <= 1);
  }
  for (int a = 1; a < argc; a++) {
    std::ifstream in(argv[a]);
    std::string hex, all{std::istreambuf_iterator<char>(in), {}};
    for (char c : all) if (isxdigit(static_cast<unsigned char>(c))) hex += c;
    Bytes f;
    for (size_t i = 0; i + 1 < hex.size(); i += 2) f.push_back(std::strtoul(hex.substr(i, 2).c_str(), nullptr, 16));
    Listener l;
    l.tick(0);
    l.feed(f.data(), f.size(), 5000);
    l.tick(10001);
    std::cout << argv[a] << ": " << f.size() << " bytes\n";
    last_line(l, true);
    CHECK(l.good_messages() == 1);
  }
  std::cout << (failures ? "FAILED\n" : "all passed\n");
  return failures != 0;
}
