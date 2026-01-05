#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Sensor hardware diagnostic tool (diagnostic.py)
Purpose: Directly read Modbus raw values,排除網頁與佇列的影響，確認感測器狀態。
"""
import time
from pymodbus.client import ModbusSerialClient

# ================= Setting Area =================
PORT = "/dev/ttyUSB0"
BAUDRATE = 3000000
SLAVE_ID = 1
# =========================================

def test_sensor():
    print(f"Connecting to sensor {PORT} @ {BAUDRATE}...")
    client = ModbusSerialClient(
        port=PORT,
        baudrate=BAUDRATE,
        parity="N", stopbits=1, bytesize=8,
        timeout=1
    )
    
    if not client.connect():
        print("❌ Failed to connect Modbus, please check USB connection or permissions (sudo).")
        return

    # Set default Slave ID (to solve TypeError problem)
    client.unit_id = SLAVE_ID

    print("✅ Connection successful! Start reading data...\n")
    print(f"{'Header':<8} | {'Raw X':<8} {'Raw Y':<8} {'Raw Z':<8} | {'G-Val X':<8} {'G-Val Y':<8} {'G-Val Z':<8}")
    print("-" * 70)

    try:
        while True:
            # 1. Read FIFO size (Address: 0x02)
            # Fix: Remove slave=... parameter, use client.unit_id instead
            rr = client.read_input_registers(address=0x02, count=1)
            
            if rr.isError():
                print("Read Error (Size)")
                time.sleep(0.1)
                continue
            
            size = rr.registers[0]
            if size == 0:
                continue

            # 2. Read data (Addr: 0x02, Count: Size + 1)
            # Limit read length to avoid timeout
            read_len = min(size, 120)
            # Ensure it is a multiple of 3 (XYZ)
            read_len = (read_len // 3) * 3
            
            if read_len == 0:
                continue

            # Fix: Remove slave=... parameter
            rr_data = client.read_input_registers(address=0x02, count=read_len + 1)
            
            if rr_data.isError():
                print("Read Error (Data)")
                continue

            # raw_packet[0] is Header (should be close to size)
            # raw_packet[1:] is data
            header_val = rr_data.registers[0]
            payload = rr_data.registers[1:]

            # Only display the first set of XYZ, for human readability
            if len(payload) >= 3:
                raw_x = payload[0]
                raw_y = payload[1]
                raw_z = payload[2]

                # Convert to Signed 16-bit
                sx = raw_x if raw_x < 32768 else raw_x - 65536
                sy = raw_y if raw_y < 32768 else raw_y - 65536
                sz = raw_z if raw_z < 32768 else raw_z - 65536

                # Convert to G value (assuming 8192 = 1G)
                gx = sx / 8192.0
                gy = sy / 8192.0
                gz = sz / 8192.0

                print(f"Size:{header_val:<3} | {raw_x:<8} {raw_y:<8} {raw_z:<8} | {gx:<8.3f} {gy:<8.3f} {gz:<8.3f}")

            # Slower, so humans can see the values
            time.sleep(0.2)

    except KeyboardInterrupt:
        print("\nStopping test")
        client.close()

if __name__ == "__main__":
    test_sensor()