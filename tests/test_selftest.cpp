// The desk self-test, run on a computer with a perfect wire, then with a bad one.
//   g++ -std=c++20 -O2 -Wall -Wextra -I. tests/test_selftest.cpp -o /tmp/test_selftest && /tmp/test_selftest
#include <iostream>
#include "hws_selftest.h"

static void run(const char *name, int damage_every, int &passed, int &failed, uint32_t &ok, uint32_t &bad, bool print) {
  hws::Listener bus;
  hws::SelfTest test(bus);
  size_t count = 0;
  std::string s;
  for (uint32_t t = 1; t < 180000; t += 100) {
    auto out = test.step(t);
    for (size_t i = 0; i < out.size(); i += 9) {     // arrives in small lumps, as on the ESP32
      auto lump = std::vector<uint8_t>(out.begin() + i, out.begin() + std::min(out.size(), i + 9));
      for (auto &b : lump)
        if (damage_every && ++count % damage_every == 0) b ^= 4;
      bus.feed(lump.data(), lump.size(), t + i);
    }
    bus.tick(t);
    while (bus.next_line(s)) {}
    while (test.next_line(s)) if (print) std::cout << "  " << s << "\n";
  }
  passed = test.passed(), failed = test.failed(), ok = test.endurance_ok(), bad = test.endurance_bad();
  std::cout << name << ": " << passed << " passed, " << failed << " failed; endurance " << ok << " ok, " << bad << " wrong\n";
}

int main() {
  int p, f; uint32_t ok, bad;
  run("perfect wire", 0, p, f, ok, bad, true);
  bool good = f == 0 && p > 60 && ok > 50 && bad == 0;
  run("no wire faults hidden: 1 byte in 700 damaged", 700, p, f, ok, bad, false);
  good = good && f > 0 && bad > 0;                   // a bad wire must be reported, never passed
  std::cout << (good ? "ALL OK\n" : "PROBLEM\n");
  return !good;
}
