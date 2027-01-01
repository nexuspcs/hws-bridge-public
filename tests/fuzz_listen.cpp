// Throws rubbish at the listener, hundreds of thousands of times over. Whatever turns up on the wire, it must not
// crash, read past the end of anything or keep growing. Half of the pieces are proper messages with a good checksum and
// random numbers in them, because rubbish alone hardly ever gets that far. Needs clang:
//
//   clang++ -std=c++20 -g -O1 -fsanitize=fuzzer,address,undefined -fno-sanitize-recover=all -Ifirmware \
//     tests/fuzz_listen.cpp -o /tmp/fuzz && /tmp/fuzz -max_total_time=60 -max_len=2000
#include <cassert>

#include "hws_listen.h"

using Bytes = std::vector<uint8_t>;

// The start of each kind of message, and how many random bytes go after it.
static const struct { Bytes start; size_t numbers; } KINDS[] = {
    {{99, 16, 0x07, 0xD1, 0, 90, 180}, 180},         // the heater's three
    {{99, 16, 0x03, 0xE9, 0, 90, 180}, 180},
    {{99, 16, 0x04, 0x43, 0, 90, 180}, 180},
    {{99, 16, 0x0F, 0xA0, 0, 90, 180}, 180},         // numbers nobody knows
    {{99, 16, 0x04, 0x6D, 0, 9, 18}, 18},            // what a dongle says: an order, its answer, a question, its answer
    {{99, 6}, 4},
    {{99, 3}, 4},
    {{99, 3, 20}, 20},
    {{99, 0x90}, 1}};

extern "C" int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size) {
  hws::Listener heater;
  uint32_t now = 0;
  for (size_t i = 0; i + 2 <= size;) {
    const uint8_t what = data[i++];
    now += data[i++] * 50;
    const auto &kind = KINDS[what / 2 % std::size(KINDS)];
    Bytes sent = what & 1 ? kind.start : Bytes{};
    const size_t want = what & 1 ? kind.numbers : what, n = std::min(want, size - i);
    sent.insert(sent.end(), data + i, data + i + n);
    i += n;
    if (what & 1) {
      sent.resize(kind.start.size() + kind.numbers);
      const uint16_t sum = hws::crc16(sent.data(), sent.size());
      sent.push_back(sum & 0xFF), sent.push_back(sum >> 8);
    }
    heater.sample(what & 2);
    heater.feed(sent.data(), sent.size(), now);
    heater.tick(now);
    std::string line;
    for (int lines = 0; heater.next_line(line); lines++)
      assert(lines < 24 && line.size() < 1200);
  }
  for (int reg : {1104, 2019, 2020, 2021})
    heater.temp(reg), heater.steady(reg);
  for (int n : {1, 2})
    assert(heater.timer(n).size() < 40);
  heater.mode(), heater.faults(), heater.status(), heater.flag(2050, 9), heater.raw(1011);
  return 0;
}
