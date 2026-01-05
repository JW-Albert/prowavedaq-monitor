#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CSV writer module

Responsible for writing vibration data to CSV files, supporting automatic file splitting, timestamp calculation, and high-performance writing.
"""

import os
import csv
import time
from datetime import datetime, timedelta
from typing import List

from loguru import logger


class CSVWriter:
    """
    CSV writer for vibration data

    Handles writing data to CSV files with automatic file splitting,
    timestamp calculation, and high-performance buffered writing.
    """

    def __init__(
        self, channels: int, output_dir: str, label: str, sample_rate: int = 7812
    ):
        """
        Initialize CSV writer

        Args:
            channels: Number of data channels (typically 3: X, Y, Z)
            output_dir: Directory to save CSV files
            label: Data label/identifier
            sample_rate: Sample rate in Hz
        """
        self.channels = channels
        self.output_dir = output_dir
        self.label = label
        self.sample_rate = sample_rate
        self.file_counter = 1
        self.current_file = None
        self.writer = None
        self.current_filename = None

        self.global_start_time = datetime.now()
        self.global_sample_count = 0
        self.last_flush_time = time.time()
        self.flush_interval = 1.0  # Flush to disk every 1 second

        logger.debug(
            f"[csv_writer] Initializing - Channels: {channels}, Rate: {sample_rate} Hz, Label: {label}"
        )
        self._create_output_directory()
        self._create_new_file()

    def _create_output_directory(self) -> None:
        """Create output directory if it doesn't exist"""
        try:
            os.makedirs(self.output_dir, exist_ok=True)
            logger.debug(f"[csv_writer] Output directory ready: {self.output_dir}")
        except Exception as e:
            logger.error(f"[csv_writer] Error creating output directory: {e}")

    def _create_new_file(self) -> None:
        """Create new CSV file with header"""
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        filename = f"{timestamp}_{self.label}_{self.file_counter:03d}.csv"
        filepath = os.path.join(self.output_dir, filename)
        self.current_filename = f"{timestamp}_{self.label}_{self.file_counter:03d}"

        try:
            # Open file with large buffer (128KB) for high-performance writing
            self.current_file = open(
                filepath, "w", newline="", encoding="utf-8", buffering=131072
            )
            self.writer = csv.writer(self.current_file)
            headers = ["Timestamp", "Channel_1(X)", "Channel_2(Y)", "Channel_3(Z)"]
            self.writer.writerow(headers)
            self.current_file.flush()
            logger.debug(
                f"[csv_writer] Created new CSV file: {filename} (file #{self.file_counter})"
            )
        except Exception as e:
            logger.error(f"[csv_writer] Error creating CSV file: {e}")

    def get_current_filename(self) -> str:
        return self.current_filename if self.current_filename else ""

    def add_data_block(self, data: List[float]) -> None:
        """
        Add data block and write to CSV with timestamps

        Args:
            data: Data array (should be multiple of channels)
        """
        if not self.writer or not data:
            logger.trace("[csv_writer] Writer not available or no data to write")
            return

        try:
            sample_interval = 1.0 / self.sample_rate
            rows = []

            # Process data in chunks of channel count
            for i in range(0, len(data), self.channels):
                # Calculate timestamp based on sample count
                elapsed_time = self.global_sample_count * sample_interval
                timestamp = self.global_start_time + timedelta(seconds=elapsed_time)
                ts_str = timestamp.strftime("%Y-%m-%d %H:%M:%S.%f")

                # Build row with timestamp and channel values
                row = [ts_str]
                for j in range(self.channels):
                    if i + j < len(data):
                        row.append(data[i + j])
                    else:
                        row.append(0.0)  # Pad with zero if incomplete

                rows.append(row)
                self.global_sample_count += 1

            # Write all rows at once (batch write for performance)
            self.writer.writerows(rows)
            logger.trace(
                f"[csv_writer] Wrote {len(rows)} rows to CSV (total samples: {self.global_sample_count})"
            )

            # Periodic flush to ensure data is written to disk
            current_time = time.time()
            if current_time - self.last_flush_time > self.flush_interval:
                self.current_file.flush()
                self.last_flush_time = current_time
                logger.trace(f"[csv_writer] Flushed buffer to disk")

        except Exception as e:
            logger.error(f"[csv_writer] Error writing CSV data: {e}")

    def update_filename(self) -> None:
        """
        Switch to new file (file splitting function)

        Called when current file reaches size limit. Closes current file
        and creates a new one with incremented counter.
        """
        if self.current_file:
            try:
                # Ensure all data is written and synced to disk
                self.current_file.flush()
                os.fsync(self.current_file.fileno())
                self.current_file.close()
                logger.debug(f"[csv_writer] Closed file #{self.file_counter - 1}")
            except Exception as e:
                logger.error(f"[csv_writer] Error closing old file: {e}")

        self.file_counter += 1
        logger.debug(
            f"[csv_writer] Switching to new file (counter: {self.file_counter})"
        )
        self._create_new_file()

    def close(self) -> None:
        """Close writer and finalize current file"""
        if self.current_file:
            try:
                logger.debug(
                    f"[csv_writer] Closing writer, finalizing file #{self.file_counter}"
                )
                self.current_file.flush()
                os.fsync(self.current_file.fileno())
                self.current_file.close()
                logger.debug(
                    f"[csv_writer] Writer closed successfully (total files: {self.file_counter}, total samples: {self.global_sample_count})"
                )
            except Exception as e:
                logger.error(f"[csv_writer] Error closing CSV file: {e}")
            self.current_file = None
            self.writer = None

    def __del__(self):
        self.close()