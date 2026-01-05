#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ProWaveDAQ device communication module

Responsible for communicating with the ProWaveDAQ device via Modbus RTU, supporting smart reading logic and high-performance data collection.
"""

import time
import threading
import configparser
import queue
from typing import List, Optional

from pymodbus.client import ModbusSerialClient

from loguru import logger


class ProWaveDAQ:
    """ProWaveDAQ device communication class"""

    REG_SAMPLE_RATE = 0x01
    REG_FIFO_STATUS = 0x02
    MAX_READ_WORDS = 123
    CHANNELS = 3

    def __init__(self):
        self.serial_port = "/dev/ttyUSB0"
        self.baud_rate = 3_000_000
        self.sample_rate = 7812
        self.slave_id = 1

        self.client: Optional[ModbusSerialClient] = None
        self.reading = False
        self.thread: Optional[threading.Thread] = None
        self.queue: "queue.Queue[List[float]]" = queue.Queue(maxsize=50000)
        self.cached_buffer_size = 0

    def init_devices(self, ini_path: str):
        """
        Initialize device from configuration file

        Args:
            ini_path: Path to configuration file
        """
        logger.debug(f"[prowavedaq] Initializing device from config: {ini_path}")
        cfg = configparser.ConfigParser()
        cfg.read(ini_path, encoding="utf-8")

        self.serial_port = cfg.get(
            "ProWaveDAQ", "serialPort", fallback=self.serial_port
        )
        self.baud_rate = cfg.getint("ProWaveDAQ", "baudRate", fallback=self.baud_rate)
        self.sample_rate = cfg.getint(
            "ProWaveDAQ", "sampleRate", fallback=self.sample_rate
        )
        self.slave_id = cfg.getint("ProWaveDAQ", "slaveID", fallback=self.slave_id)

        logger.debug(
            f"[prowavedaq] Config loaded - Port: {self.serial_port}, Baud: {self.baud_rate}, Rate: {self.sample_rate} Hz, Slave ID: {self.slave_id}"
        )

        if not self._connect():
            raise RuntimeError("Modbus connect failed")

        self._set_sample_rate()
        self._flush_hardware_buffer()

    def _connect(self) -> bool:
        """
        Connect to Modbus device via serial port

        Returns:
            True if connection successful, False otherwise
        """
        logger.debug(f"[prowavedaq] Connecting to Modbus device on {self.serial_port}")
        self.client = ModbusSerialClient(
            port=self.serial_port,
            baudrate=self.baud_rate,
            parity="N",
            stopbits=1,
            bytesize=8,
            timeout=0.5,
            framer="rtu",
        )
        if not self.client.connect():
            logger.error(f"[prowavedaq] Failed to connect to {self.serial_port}")
            return False

        self.client.unit_id = self.slave_id
        self.client.framer.skip_encode_mobile = True
        logger.info(
            f"[prowavedaq] Modbus connection established on {self.serial_port} (Slave ID: {self.slave_id})"
        )
        return True

    def _set_sample_rate(self):
        """Set sample rate on device"""
        logger.debug(f"[prowavedaq] Setting sample rate to {self.sample_rate} Hz")
        r = self.client.write_register(self.REG_SAMPLE_RATE, self.sample_rate)
        if r.isError():
            logger.error(
                f"[prowavedaq] Failed to set sample rate to {self.sample_rate} Hz"
            )
        else:
            logger.debug(
                f"[prowavedaq] Sample rate successfully set to {self.sample_rate} Hz"
            )

    def _flush_hardware_buffer(self):
        """
        Flush hardware buffer to avoid delay at startup

        Clears old data from device FIFO buffer to ensure real-time data collection.
        """
        logger.debug("[prowavedaq] Flushing hardware buffer (clearing old data)...")
        dropped_packets = 0
        try:
            for i in range(500):
                size = self._read_fifo_size()
                if size < 100:
                    logger.trace(
                        f"[prowavedaq] Buffer size below threshold ({size}), flush complete"
                    )
                    break
                read_count = min(size, self.MAX_READ_WORDS)
                self.client.read_input_registers(
                    address=self.REG_FIFO_STATUS, count=read_count + 1
                )
                dropped_packets += 1
                if i % 50 == 0:
                    logger.trace(
                        f"[prowavedaq] Flushing... dropped {dropped_packets} packets so far"
                    )

            logger.info(
                f"[prowavedaq] Buffer flushed. Dropped {dropped_packets} packets. System is now real-time."
            )
        except Exception as e:
            logger.warning(f"[prowavedaq] Flush warning: {e}")

    def start_reading(self):
        """Start reading data from device in background thread"""
        if self.reading:
            logger.warning("[prowavedaq] Reading already started, ignoring request")
            return

        logger.debug("[prowavedaq] Starting data reading thread")
        self.reading = True
        self.thread = threading.Thread(target=self._read_loop, daemon=True)
        self.thread.start()
        logger.info("[prowavedaq] Data reading started (High Performance Mode)")

    def stop_reading(self):
        """Stop reading data and close connection"""
        logger.debug("[prowavedaq] Stopping data reading")
        self.reading = False
        if self.thread:
            logger.debug("[prowavedaq] Waiting for read thread to finish")
            self.thread.join()
        if self.client:
            logger.debug("[prowavedaq] Closing Modbus connection")
            self.client.close()
        logger.info("[prowavedaq] Data reading stopped")

    def get_data(self) -> List[float]:
        """
        Get available data from queue (non-blocking)

        Returns:
            List of float values, or empty list if no data available
        """
        try:
            data = self.queue.get_nowait()
            logger.trace(f"[prowavedaq] Retrieved {len(data)} data points from queue")
            return data
        except queue.Empty:
            return []

    def get_sample_rate(self) -> int:
        return self.sample_rate

    def _read_loop(self):
        """
        High-speed read loop, using local cache to reduce Modbus communication

        Uses cached buffer size to minimize Modbus queries and maximize throughput.
        """
        logger.debug("[prowavedaq] Read loop started (Optimized high-performance mode)")
        self.cached_buffer_size = 0
        read_count = 0
        error_count = 0

        while self.reading:
            try:
                # Read FIFO size only when cache is empty
                if self.cached_buffer_size == 0:
                    self.cached_buffer_size = self._read_fifo_size()
                    if self.cached_buffer_size == 0:
                        time.sleep(0.001)  # No data available, short sleep
                        continue

                # Calculate how many samples to read (must be multiple of channels)
                count_to_read = min(self.cached_buffer_size, self.MAX_READ_WORDS)
                count_to_read = (count_to_read // self.CHANNELS) * self.CHANNELS

                if count_to_read == 0:
                    self.cached_buffer_size = 0
                    continue

                # Read data from device
                r = self.client.read_input_registers(
                    address=self.REG_FIFO_STATUS, count=count_to_read + 1
                )

                if r.isError() or not r.registers:
                    error_count += 1
                    if error_count % 100 == 0:
                        logger.warning(
                            f"[prowavedaq] Read errors: {error_count} (last error: {r.isError() if r.isError() else 'no registers'})"
                        )
                    self.cached_buffer_size = 0
                    continue

                # Update cached buffer size and extract payload
                self.cached_buffer_size = r.registers[0]
                payload = r.registers[1:]
                samples = self._convert_to_float(payload)

                if samples:
                    self._push(samples)
                    read_count += 1
                    if read_count % 1000 == 0:
                        logger.trace(
                            f"[prowavedaq] Read {read_count} data chunks, queue size: {self.queue.qsize()}"
                        )

            except Exception as e:
                logger.error(f"[prowavedaq] Read loop error: {e}")
                self.cached_buffer_size = 0
                time.sleep(0.1)

        logger.debug(
            f"[prowavedaq] Read loop stopped (total reads: {read_count}, errors: {error_count})"
        )

    def _read_fifo_size(self) -> int:
        """
        Read current FIFO buffer size from device

        Returns:
            Number of words in FIFO buffer, or 0 if error
        """
        r = self.client.read_input_registers(address=self.REG_FIFO_STATUS, count=1)
        if r.isError() or not r.registers:
            logger.trace("[prowavedaq] Failed to read FIFO size")
            return 0
        size = r.registers[0]
        logger.trace(f"[prowavedaq] FIFO size: {size} words")
        return size

    def _convert_to_float(self, raw: List[int]) -> List[float]:
        """
        Convert raw integer values to float

        Args:
            raw: List of 16-bit integer values from Modbus

        Returns:
            List of float values (normalized)
        """
        out: List[float] = []
        for v in raw:
            # Convert unsigned 16-bit to signed
            signed = v if v < 32768 else v - 65536
            # Normalize to float (divide by 8192)
            out.append(signed / 8192.0)
        logger.trace(f"[prowavedaq] Converted {len(raw)} integers to {len(out)} floats")
        return out

    def _push(self, data: List[float]):
        """
        Push data into queue, discard oldest data when queue is full

        Args:
            data: Data array to push
        """
        try:
            self.queue.put_nowait(data)
            logger.trace(
                f"[prowavedaq] Pushed {len(data)} points to queue (queue size: {self.queue.qsize()})"
            )
        except queue.Full:
            # Queue full - remove oldest data and add new
            try:
                dropped = self.queue.get_nowait()
                self.queue.put_nowait(data)
                logger.trace(
                    f"[prowavedaq] Queue full, dropped {len(dropped)} old points, added {len(data)} new points"
                )
            except queue.Empty:
                logger.warning("[prowavedaq] Queue operation failed (empty after full)")
                pass
