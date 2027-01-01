# Building it

Every step has a drawing, and every step gets tested before the next one. Read [Before you start](../README.md#before-you-start) first.

## Parts

![Three photos side by side. A small black ESP32 board between my fingers, a narrow blue RS485 module with a green screw terminal, and a blue power converter on grey felt.](images/three-parts.jpg)

- A small ESP32-C3 board, the "SuperMini" kind with 16 pins
- RS485 modules with a MAX485 chip and a green screw terminal. Buy four: one to listen, one to pretend, one to stay untouched and one for the mistake
- Three 10k resistors and one of 470 ohms
- A breadboard and jumper wires
- A kit of 5 pin plugs that fit the heater's. On mine those are SM plugs
- Three lever connectors
- A multimeter

For the circuit board as well: stripboard, a converter that makes 5 volts out of 12 (LM2596), a 500 mA fuse with its holder, and sockets for the pins of both modules.

The main parts came to about $70. The resistors, the wire and the other small bits I had lying around.

## 1. Prepare the modules

![What to take off, what to join and what to measure](images/prepare-the-listener.svg)

One module becomes the LISTENER.

- **The 120 ohm resistor comes off.** It's meant for the two ends of a long line. Measure it before you take it off. I forgot, and had to measure an untouched spare instead.
- **RE and DE get joined,** so the module is always doing one thing or the other.

The TALKER stays as it is.

## 2. Rehearse at the desk

![Every wire of the rehearsal, hole by hole](images/rehearsal.svg)

If you copy one thing from this, make it this part. The TALKER plays the heater. It sends made-up messages in the real format through real wires, and the LISTENER has to read them back.

The module runs on 5 volts and the ESP32's pins want 3.3. R1, R2 and R3 bring the signal down. Keep R1's legs and R2's legs apart, because there's 5 volts on one and a 3.3 volt pin on the other.

Then flash `firmware/hws-bridge-rehearsal.yaml`. "Good: 10 messages in 10 s" means that it works. Now break it on purpose, one thing at a time: swap A and B, pull both off, pull RO off. You'll see what each fault looks like before you stand at the heater.

`firmware/hws-bridge-selftest.yaml` uses the same wiring and runs 69 checks, damaged messages included. Mine passed all 69, then read random messages for half an hour.

**Both of these send. Never connect them to the heater.** Their messages go to an address the heater doesn't listen to, but don't rely on that.

## 3. Measure at the heater

![Your own plug on the heater, and what the three wires should read](images/measure-first.svg)

Make a plug with only the three middle wires: ground and the two for data. Leave the 12 volt wire out, so no mistake of yours can put 12 volts anywhere.

<img src="images/own-plug.jpg" width="480" alt="My own plug from above. Three of its five places have a pin in them, with a black, a white and a yellow wire.">

## 4. Listen

![Every wire at the heater, hole by hole](images/at-the-heater.svg)

Take the TALKER off. RE and DE both go to ground and DI stays empty, so the module can't say a word, whatever the firmware does.

Flash `firmware/hws-bridge-listen.yaml` or the ready-made file at the desk, then go to the heater. Compare the temperature with the heater's own display, and the timers with the ones you set.

If it says anything but "Good", look in [troubleshooting.md](troubleshooting.md).

## 5. The circuit board

![Mine from above, with the power lead and the cable to the heater. Blue wires join the strips underneath.](images/board-from-above.jpg)

![What's joined to what](images/circuit.svg)

![Where every part sits on the stripboard](images/stripboard.svg)

It runs on the heater's own 12 volts and draws about 0.04 amps.

- **Set the converter to 5.0 volts before anything else is connected to it.**
- **R4 is 470 ohms, not the usual 10k.** An ESP32 prints a few lines on pin 21 every time it starts. The module has two resistors of its own that switch its transmitter on, and a 10k would lose against them, so the heater would get those lines. With 470 ohms I measured 0.43 volts, and anything under 0.8 is off.
- **Wires 6 and 8 are only for sending.** Leave them out and the board can only listen.
- **USB and the converter never at the same time.** The ESP32 sits in sockets, so pull it out to flash it, or update it over Wi-Fi.

A few things that helped:

- Count the holes on the plain side, push a wire through and cut the copper where it comes out. The copper side is a mirror image, and it's easy to cut the wrong hole.
- Plug the modules in while you solder their sockets. They hold the sockets straight.
- Put hot glue on the power leads. A tug then pulls on the glue and not on the joint.
- Look at the board's antenna before you build it in. Mine has a weak signal even near an access point.
