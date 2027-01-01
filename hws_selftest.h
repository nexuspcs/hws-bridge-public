#pragma once
// Self-test for the desk, used only by hws-bridge-selftest.yaml with the talker module fitted.
//
// Sends messages out through the talker, reads them back through the listener,
// and compares what was decoded with what was sent. Address 200, like pretend(),
// so the heater would ignore them. Still: NEVER connect this to the heater.
//
// Plain C++ like the decoder, so tests/test_selftest.cpp can run it on a computer.

#include <functional>

#include "hws_listen.h"

namespace hws {

class SelfTest {
 public:
  explicit SelfTest(Listener &l) : bus_(l) { build_(); }

  // Call every 100 ms. Returns the next bytes to transmit: 96 bytes take 100 ms at 9600 baud.
  std::vector<uint8_t> step(uint32_t now) {
    if (first_) {
      first_ = false;
      wait_until_ = now + 3000;
    }
    if (static_cast<int32_t>(now - wait_until_) < 0)
      return {};
    if (sent_ < tx_.size()) {
      const size_t n = std::min<size_t>(96, tx_.size() - sent_);
      std::vector<uint8_t> out(tx_.begin() + sent_, tx_.begin() + sent_ + n);
      sent_ += n;
      if (sent_ == tx_.size())
        wait_until_ = now + 300;                     // let the last bytes arrive and be decoded
      return out;
    }
    if (busy_)
      finish_(now);
    start_();
    return step_first_();
  }

  bool next_line(std::string &out) {
    if (lines_.empty())
      return false;
    out = std::move(lines_.front());
    lines_.pop_front();
    return true;
  }
  int passed() const { return passed_; }
  int failed() const { return failed_; }
  bool finished() const { return at_ >= cases_.size(); }
  uint32_t endurance_ok() const { return end_ok_; }
  uint32_t endurance_bad() const { return end_bad_; }

 private:
  using Bytes = std::vector<uint8_t>;
  struct Case {
    const char *group;
    std::string name;
    std::function<Bytes()> make;
    int messages;                                    // how many good messages must be counted
    std::function<bool()> check;
  };

  static void seal_(Bytes &f) {
    const uint16_t c = crc16(f.data(), 187);
    f[187] = c & 0xFF, f[188] = c >> 8;
  }
  static Bytes with_(int which, std::initializer_list<std::pair<int, int>> regs) {
    Bytes f = pretend(which);
    const int start = f[2] << 8 | f[3];
    for (const auto &r : regs) {
      f[7 + 2 * (r.first - start)] = r.second >> 8;
      f[8 + 2 * (r.first - start)] = r.second & 0xFF;
    }
    seal_(f);
    return f;
  }
  uint32_t rnd_() {                                  // xorshift: repeatable, no hardware needed
    seed_ ^= seed_ << 13, seed_ ^= seed_ >> 17, seed_ ^= seed_ << 5;
    return seed_;
  }
  Bytes random_(int which) {                         // all 90 registers random, remembered for the check
    Bytes f = pretend(which);
    for (int i = 0; i < 180; i++)
      f[7 + i] = rnd_() >> 8;
    seal_(f);
    want_ = f;
    return f;
  }
  bool same_() const {
    const int start = want_[2] << 8 | want_[3];
    for (int i = 0; i < 90; i++)
      if (bus_.raw(start + i) != (want_[7 + 2 * i] << 8 | want_[8 + 2 * i]))
        return false;
    return true;
  }

  void add_(const char *g, std::string n, std::function<Bytes()> m, int msgs, std::function<bool()> c) {
    cases_.push_back({g, std::move(n), std::move(m), msgs, std::move(c)});
  }

  void build_() {
    const char *g = "Temperatures";
    for (int c = 0; c <= 75; c += 5)
      add_(g, std::to_string(c) + " C", [c] { return with_(0, {{2021, c * 2 + 60}, {2020, c * 2 + 61}, {2019, 80 - c}}); }, 1,
           [this, c] { return bus_.temp(2021) == c && bus_.temp(2020) == c + 0.5f && bus_.temp(2019) == (20 - c) * 0.5f; });
    g = "Setpoint";
    for (int c = 38; c <= 70; c += 4)
      add_(g, std::to_string(c) + " C", [c] { return with_(2, {{1104, c * 2 + 60}}); }, 1,
           [this, c] { return bus_.temp(1104) == c; });
    g = "Modes";
    static const std::pair<int, const char *> MODES[] = {{0, "Intelligent"}, {2, "Eco"}, {3, "Hybrid"},
                                                         {4, "High demand"}, {7, "Vacation"}, {8, "Boost"}};
    for (const auto &m : MODES)
      add_(g, m.second, [m] { return with_(1, {{1012, m.first}}); }, 1, [this, m] { return bus_.mode() == m.second; });
    g = "On and off";
    for (int v = 0; v < 2; v++)
      add_(g, v ? "power on" : "power off", [v] { return with_(1, {{1011, v}}); }, 1, [this, v] { return bus_.raw(1011) == v; });
    for (int v = 0; v < 4; v++)
      add_(g, std::string("heat pump ") + (v & 1 ? "on" : "off") + ", booster " + (v & 2 ? "on" : "off"),
           [v] { return with_(0, {{2050, v << 8}}); }, 1,
           [this, v] { return bus_.flag(2050, 8) == (v & 1) && bus_.flag(2050, 9) == v >> 1; });
    g = "Fault codes";
    static const std::pair<int, const char *> FAULTS[] = {
        {0, "None"}, {1, "P04 air sensor"}, {2, "P01 bottom sensor"}, {4, "P02 top sensor"}, {8, "P05 coil sensor"},
        {16, "P07 suction sensor"}, {32, "P034 solar sensor"}, {256, "E01 high pressure"}, {512, "E02 low pressure"},
        {8192, "E09 tank frost protection"}, {258, "P01 bottom sensor, E01 high pressure"}};
    for (const auto &f : FAULTS)
      add_(g, f.second, [f] { return with_(0, {{2085, f.first}}); }, 1, [this, f] { return bus_.faults() == f.second; });

    // Each of these follows a good message reading 44.0 and tries to change it to 20.0.
    g = "Damaged messages thrown away";
    auto still44 = [this] { return bus_.temp(2021) == 44; };
    auto now20 = [this] { return bus_.temp(2021) == 20; };
    auto good44 = [] { return pretend(0); };
    auto twenty = [] { return with_(0, {{2021, 100}}); };
    add_(g, "start from 44.0", good44, 1, still44);
    for (int at : {0, 6, 48, 100, 187})
      add_(g, "one wrong bit in byte " + std::to_string(at + 1), [twenty, at] { Bytes f = twenty(); f[at] ^= 0x10; return f; }, 0, still44);
    add_(g, "one byte missing", [twenty] { Bytes f = twenty(); f.erase(f.begin() + 90); return f; }, 0, still44);
    add_(g, "one byte extra", [twenty] { Bytes f = twenty(); f.insert(f.begin() + 90, 0x55); return f; }, 0, still44);
    add_(g, "cut off half way", [twenty] { Bytes f = twenty(); f.resize(95); return f; }, 0, still44);
    g = "Recovers straight after";
    add_(g, "good message after the damage", twenty, 1, now20);
    add_(g, "60 bytes of noise, then a good one", [this] {
      Bytes f;
      for (int i = 0; i < 60; i++) f.push_back(rnd_() >> 8);
      const Bytes p = pretend(0);
      f.insert(f.end(), p.begin(), p.end());
      return f;
    }, 1, still44);
    add_(g, "three messages with no gap", [] {
      Bytes f = with_(0, {{2021, 100}});
      for (const Bytes &p : {with_(1, {{1012, 4}}), with_(2, {{1104, 180}})}) f.insert(f.end(), p.begin(), p.end());
      return f;
    }, 3, [this] { return bus_.temp(2021) == 20 && bus_.mode() == "High demand" && bus_.temp(1104) == 60; });
    g = "All 270 registers, random values";
    for (int i = 0; i < 9; i++)
      add_(g, "round " + std::to_string(i + 1), [this, i] { return random_(i % 3); }, 1, [this] { return same_(); });
  }

  void start_() {
    tx_ = finished() ? random_(turn_++ % 3) : cases_[at_].make();
    before_ = bus_.good_messages();
    sent_ = 0;
    busy_ = true;
  }
  Bytes step_first_() {
    const size_t n = std::min<size_t>(96, tx_.size());
    sent_ = n;
    return Bytes(tx_.begin(), tx_.begin() + n);
  }

  void finish_(uint32_t now) {
    busy_ = false;
    const int got = bus_.good_messages() - before_;
    if (finished()) {                                // endurance: keeps going until unplugged
      (got == 1 && same_() ? end_ok_ : end_bad_)++;
      if (now - end_said_ >= 30000) {
        end_said_ = now;
        lines_.push_back("Endurance: " + std::to_string(end_ok_) + " random messages read back perfectly, " +
                         std::to_string(end_bad_) + " wrong");
      }
      return;
    }
    const Case &c = cases_[at_];
    const bool ok = got == c.messages && c.check();
    ok ? passed_++ : failed_++;
    ok ? group_ok_++ : group_bad_++;
    if (!ok)
      lines_.push_back(std::string("FAIL  ") + c.group + ": " + c.name + " (" + std::to_string(got) + " good messages, wanted " +
                       std::to_string(c.messages) + ")");
    at_++;
    if (finished() || strcmp(cases_[at_].group, c.group) != 0) {
      lines_.push_back(std::string(group_bad_ ? "FAIL  " : "pass  ") + c.group + ": " + std::to_string(group_ok_) + " of " +
                       std::to_string(group_ok_ + group_bad_));
      group_ok_ = group_bad_ = 0;
    }
    if (finished()) {
      lines_.push_back((failed_ ? "SELF-TEST FAILED: " : "SELF-TEST PASSED: ") + std::to_string(passed_) + " of " +
                       std::to_string(cases_.size()) + ". Now running the endurance test, a line every 30 s.");
      end_said_ = now;
    }
  }

  Listener &bus_;
  std::vector<Case> cases_;
  std::deque<std::string> lines_;
  Bytes tx_, want_;
  size_t at_{0}, sent_{0};
  bool first_{true}, busy_{false};
  uint32_t wait_until_{0}, before_{0}, seed_{0x1D872B41}, turn_{0}, end_ok_{0}, end_bad_{0}, end_said_{0};
  int passed_{0}, failed_{0}, group_ok_{0}, group_bad_{0};
};

}  // namespace hws
