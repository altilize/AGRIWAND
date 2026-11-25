# AgriWand (Prototype): Raspberry Pi Soil Logger

First prototype of the AgriWand handheld soil probe: a Raspberry Pi script that reads an RS485 NPK soil sensor, tags each reading with GPS and logs sessions as JSON on command from an ESP32 display.

<!-- TODO: add demo GIF/photo -->

> The complete device (button workflow, crash recovery, clock sync, field history and the ESP32 LVGL UI source) is in [AW-GOES-TO-JAPAN](https://github.com/altilize/AW-GOES-TO-JAPAN). Recorded sessions can be analysed with [TERRA-CORE](https://github.com/altilize/TERRA-CORE).

## Overview

The Pi waits for single-character commands from an ESP32 screen over USB serial. On each "collect" command it reads the soil sensor via Modbus RTU, takes the latest GPS fix from a background thread, sends the values back to the screen and, while a session is active, appends the point to a JSON file.

## Features

- 8-in-1 soil sensor over Modbus RTU (register 0-6: moisture, temperature, EC, pH, N, P, K)
- Non-blocking GPS reader: buffers UART data and parses only the newest complete NMEA RMC sentence
- Thread-safe GPS state shared through a lock
- USB auto-detection of the ESP32 (`CP2102`) and the RS485 adapter (`USB Serial`)
- Auto-save after every point to avoid data loss; automatic reconnect if the ESP32 cable drops

## Architecture

```mermaid
flowchart LR
    SOIL[Soil sensor RS485] -- Modbus RTU 9600 --> PI[Raspberry Pi main.py]
    GPS[GPS UART /dev/ttyS0] -- NMEA --> PI
    ESP[ESP32 display] -- "1 start / 2 collect / 3 stop" --> PI
    PI -- "DATA:T=..|H=..|PH=..|EC=..|N=..|P=..|K=..<br/>MSG:REC_STARTED / FILE_SAVED / ..." --> ESP
    PI --> F[(data/agri_wand_TIMESTAMP.json)]
```

## Tech stack

- **Hardware:** Raspberry Pi, 8-in-1 RS485 soil sensor with USB-RS485 adapter, UART GPS, ESP32 display board
- **Software:** Python 3, pyserial, minimalmodbus, threading

## Repository structure

```
main.py           Logger: GPS thread, port detection, command loop, JSON storage
requirements.txt  Python dependencies
```

## Setup

```bash
git clone https://github.com/altilize/AGRIWAND.git
cd AGRIWAND
pip install -r requirements.txt
python3 main.py
```

Enable the Pi hardware UART for the GPS so it is available at `/dev/ttyS0`. Sessions are written to `data/` in the working directory.

## My role

Moses Jaguar Ersaptiarso (R2C UKSW) wrote this prototype logger.
