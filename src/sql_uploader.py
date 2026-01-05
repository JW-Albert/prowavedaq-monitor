#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SQL uploader module

Responsible for uploading vibration data to SQL server (MySQL/MariaDB), supporting dynamic table creation and batch insertion.
"""

import time
import os
import csv
from datetime import datetime
from typing import List, Optional, Dict
import threading
from loguru import logger

try:
    import pymysql

    PYMySQL_AVAILABLE = True
except:
    logger.warning("[sql_uploader] pymysql not installed, SQL uploader will not work")
    PYMySQL_AVAILABLE = False


class SQLUploader:
    """
    SQL uploader class, supports dynamic table creation and batch insertion

    Handles uploading vibration data to MySQL/MariaDB database with automatic
    table creation, batch inserts, and connection management.
    """

    def __init__(self, channels: int, label: str, sql_config: Dict[str, str]):
        """
        Initialize SQL uploader

        Args:
            channels: Number of data channels (typically 3: X, Y, Z)
            label: Data label/identifier
            sql_config: Database configuration dictionary
        """
        self.channels = channels
        self.label = label
        self.sql_config = sql_config
        self.connection: Optional[object] = None
        self.cursor: Optional[object] = None
        self.upload_lock = threading.Lock()
        self.is_connected = False
        self.current_table_name = None

        logger.debug(
            f"[sql_uploader] Initialized - Channels: {channels}, Label: {label}, Host: {sql_config.get('host')}"
        )

    def _get_connection(self):
        """
        Get database connection (using pymysql)

        Returns:
            Database connection object

        Raises:
            ImportError: If pymysql is not installed
            Exception: If connection fails
        """
        if not PYMySQL_AVAILABLE:
            raise ImportError("pymysql not installed, SQL uploader will not work")

        host = self.sql_config.get("host", "localhost")
        port = int(self.sql_config.get("port", 3306))
        database = self.sql_config.get("database", "daq-prowavedaq-data")

        logger.debug(f"[sql_uploader] Connecting to database: {host}:{port}/{database}")
        try:
            conn = pymysql.connect(
                host=host,
                port=port,
                user=self.sql_config.get("user", "SQL_USER_PLACEHOLDER"),
                password=self.sql_config.get("password", "SQL_PASSWORD_PLACEHOLDER"),
                database=database,
                charset="utf8mb4",
                autocommit=False,
            )
            logger.debug(f"[sql_uploader] Database connection established")
            return conn
        except Exception as e:
            logger.error(f"[sql_uploader] SQL connection failed: {e}")
            raise

    def _sanitize_table_name(self, table_name: str) -> str:
        """Clean table name, ensure it conforms to SQL naming conventions"""
        import re

        sanitized = re.sub(r"[^a-zA-Z0-9_]", "_", table_name)
        if sanitized and sanitized[0].isdigit():
            sanitized = "t_" + sanitized
        if not sanitized:
            sanitized = "vibration_data"
        return sanitized

    def create_table(self, table_name: str) -> bool:
        """
        Create new table (table name corresponds to CSV file name)

        Args:
            table_name: Name for the table (will be sanitized)

        Returns:
            True if table created successfully, False otherwise
        """
        logger.debug(f"[sql_uploader] Creating table for: {table_name}")
        try:
            sanitized_table_name = self._sanitize_table_name(table_name)
            logger.trace(f"[sql_uploader] Sanitized table name: {sanitized_table_name}")

            if not self.connection:
                if not self._reconnect():
                    logger.error(
                        "[sql_uploader] Failed to create SQL table: connection failed"
                    )
                    return False

            try:
                self.connection.ping(reconnect=True)
            except:
                if not self._reconnect():
                    logger.error(
                        "[sql_uploader] Failed to create SQL table: connection failed"
                    )
                    return False

            if not self.cursor:
                self.cursor = self.connection.cursor()

            # timestamp with 6 decimal places
            create_table_sql = f"""
            CREATE TABLE IF NOT EXISTS `{sanitized_table_name}` (
                id BIGINT AUTO_INCREMENT PRIMARY KEY,
                timestamp DATETIME(6) NOT NULL,
                label VARCHAR(255) NOT NULL,
                channel_1 DOUBLE NOT NULL,
                channel_2 DOUBLE NOT NULL,
                channel_3 DOUBLE NOT NULL,
                INDEX idx_timestamp (timestamp),
                INDEX idx_label (label)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            """

            self.cursor.execute(create_table_sql)
            self.connection.commit()
            self.current_table_name = sanitized_table_name
            self.is_connected = True
            logger.info(
                f"[sql_uploader] SQL table created: {sanitized_table_name} (corresponding CSV: {table_name})"
            )
            return True

        except Exception as e:
            logger.error(f"[sql_uploader] Failed to create SQL table: {e}")
            self.is_connected = False
            return False

    def _reconnect(self) -> bool:
        """
        Reconnect to SQL server

        Returns:
            True if reconnection successful, False otherwise
        """
        logger.debug("[sql_uploader] Attempting to reconnect to SQL server")
        try:
            if self.connection:
                try:
                    self.connection.close()
                    logger.trace("[sql_uploader] Closed old connection")
                except:
                    pass

            self.connection = self._get_connection()
            self.cursor = self.connection.cursor()
            self.is_connected = True
            logger.info("[sql_uploader] SQL connection reestablished")
            return True
        except Exception as e:
            logger.error(f"[sql_uploader] Failed to reconnect to SQL server: {e}")
            self.is_connected = False
            return False

    def add_data_block(self, data: List[float]) -> bool:
        """
        Add data block to SQL server using batch insert

        Args:
            data: Data array (should be multiple of channels)

        Returns:
            True if insert successful, False otherwise
        """
        if not data or not self.is_connected:
            logger.trace(
                f"[sql_uploader] Skipping insert - data: {len(data) if data else 0}, connected: {self.is_connected}"
            )
            return False

        logger.trace(f"[sql_uploader] Adding {len(data)} data points to SQL server")
        # Use thread lock to ensure multi-thread safety
        with self.upload_lock:
            max_retries = 3  # Maximum 3 retries
            retry_count = 0

            while retry_count < max_retries:
                try:
                    if not self.connection:
                        if not self._reconnect():
                            retry_count += 1
                            time.sleep(0.1 * retry_count)
                            logger.error(
                                f"[sql_uploader] Failed to add data block: connection failed, retry count: {retry_count}"
                            )
                            continue

                    try:
                        self.connection.ping(reconnect=True)
                    except:
                        if not self._reconnect():
                            retry_count += 1
                            time.sleep(0.1 * retry_count)
                            logger.error(
                                f"[sql_uploader] Failed to add data block: connection failed, retry count: {retry_count}"
                            )
                            continue

                    if not self.current_table_name:
                        logger.error(
                            "[sql_uploader] SQL table name not set, cannot insert data. Please call create_table() to create table"
                        )
                        return False

                    insert_sql = f"""
                    INSERT INTO `{self.current_table_name}` (timestamp, label, channel_1, channel_2, channel_3)
                    VALUES (%s, %s, %s, %s, %s)
                    """

                    timestamp = datetime.now()
                    rows_to_insert = []

                    for i in range(0, len(data), self.channels):
                        row_data = [
                            timestamp,
                            self.label,
                            data[i] if i < len(data) else 0.0,
                            data[i + 1] if i + 1 < len(data) else 0.0,
                            data[i + 2] if i + 2 < len(data) else 0.0,
                        ]
                        rows_to_insert.append(tuple(row_data))

                    if rows_to_insert:
                        if not self.cursor:
                            self.cursor = self.connection.cursor()

                        # Batch insert for performance
                        self.cursor.executemany(insert_sql, rows_to_insert)
                        self.connection.commit()
                        logger.trace(
                            f"[sql_uploader] Successfully inserted {len(rows_to_insert)} rows"
                        )

                        return True

                except Exception as e:
                    logger.error(
                        f"[sql_uploader] Failed to insert data (attempt {retry_count + 1}/{max_retries}): {e}"
                    )
                    try:
                        if self.connection:
                            self.connection.rollback()
                    except:
                        pass

                    self.is_connected = False
                    retry_count += 1

                    if retry_count < max_retries:
                        time.sleep(0.1 * retry_count)
                        if not self._reconnect():
                            continue
                    else:
                        logger.error(
                            f"[sql_uploader] Failed to insert data after {max_retries} attempts, giving up"
                        )
                        return False

            return False

    def upload_from_csv_file(
        self, csv_file_path: str, table_name: Optional[str] = None
    ) -> bool:
        """
        Read data from CSV file and upload to SQL server

        Args:
            csv_file_path: Path to CSV file
            table_name: Optional table name (if not provided, inferred from filename)

        Returns:
            True if upload successful, False otherwise
        """
        logger.debug(f"[sql_uploader] Uploading CSV file: {csv_file_path}")
        if not os.path.exists(csv_file_path):
            logger.error(f"[sql_uploader] CSV file not found: {csv_file_path}")
            return False

        # If table name is not specified, infer it from the CSV file name
        if not table_name:
            filename = os.path.basename(csv_file_path)
            table_name = os.path.splitext(filename)[0]
            logger.trace(
                f"[sql_uploader] Inferred table name from filename: {table_name}"
            )

        # Clean table name
        sanitized_table_name = self._sanitize_table_name(table_name)
        logger.trace(
            f"[sql_uploader] Using sanitized table name: {sanitized_table_name}"
        )

        # Ensure table exists
        if sanitized_table_name != self.current_table_name:
            if not self.create_table(table_name):
                logger.error(
                    f"[sql_uploader] Failed to create SQL table: {sanitized_table_name}"
                )
                return False

        # Read CSV file
        try:
            rows_to_insert = []
            with open(csv_file_path, "r", encoding="utf-8") as f:
                reader = csv.reader(f)
                next(reader)  # Skip header row

                for row in reader:
                    if len(row) < 4:
                        continue

                    try:
                        timestamp_str = row[0]
                        channel_1 = float(row[1])
                        channel_2 = float(row[2])
                        channel_3 = float(row[3])

                        # 解析時間戳記
                        try:
                            timestamp = datetime.fromisoformat(timestamp_str)
                        except:
                            timestamp = datetime.now()

                        rows_to_insert.append(
                            (timestamp, self.label, channel_1, channel_2, channel_3)
                        )
                    except (ValueError, IndexError) as e:
                        logger.warning(
                            f"[sql_uploader] Skipping invalid CSV row: {row}, error: {e}"
                        )
                        continue

            if not rows_to_insert:
                logger.warning(
                    f"[sql_uploader] CSV file has no valid data: {csv_file_path}"
                )
                return True  # File is empty,视为成功

            # Batch upload
            with self.upload_lock:
                max_retries = 3
                retry_count = 0

                while retry_count < max_retries:
                    try:
                        if not self.connection:
                            if not self._reconnect():
                                retry_count += 1
                                time.sleep(0.1 * retry_count)
                                continue

                        try:
                            if PYMySQL_AVAILABLE:
                                self.connection.ping(reconnect=True)
                            else:
                                if not self.connection.is_connected():
                                    if not self._reconnect():
                                        retry_count += 1
                                        time.sleep(0.1 * retry_count)
                                        continue
                        except:
                            if not self._reconnect():
                                retry_count += 1
                                time.sleep(0.1 * retry_count)
                                continue

                        if not self.cursor:
                            self.cursor = self.connection.cursor()

                        insert_sql = f"""
                        INSERT INTO `{sanitized_table_name}` (timestamp, label, channel_1, channel_2, channel_3)
                        VALUES (%s, %s, %s, %s, %s)
                        """

                        # Batch insert for performance
                        self.cursor.executemany(insert_sql, rows_to_insert)
                        self.connection.commit()

                        logger.info(
                            f"[sql_uploader] Successfully uploaded {len(rows_to_insert)} rows from CSV to table: {sanitized_table_name}"
                        )
                        return True

                    except Exception as e:
                        logger.error(
                            f"[sql_uploader] Failed to upload CSV data (attempt {retry_count + 1}/{max_retries}): {e}"
                        )
                        try:
                            if self.connection:
                                self.connection.rollback()
                        except:
                            pass

                        self.is_connected = False
                        retry_count += 1

                        if retry_count < max_retries:
                            time.sleep(0.1 * retry_count)
                            if not self._reconnect():
                                continue
                        else:
                            logger.error(
                                f"[sql_uploader] Failed to upload CSV data after {max_retries} attempts"
                            )
                            return False

                return False

        except Exception as e:
            logger.error(f"[sql_uploader] Error reading CSV file: {e}")
            return False

    def close(self) -> None:
        """Close SQL connection and cleanup resources"""
        logger.debug("[sql_uploader] Closing SQL connection")
        with self.upload_lock:
            try:
                if self.cursor:
                    self.cursor.close()
                    self.cursor = None
                    logger.trace("[sql_uploader] Cursor closed")
                if self.connection:
                    self.connection.close()
                    self.connection = None
                    logger.trace("[sql_uploader] Connection closed")
                self.is_connected = False
                logger.info("[sql_uploader] SQL connection closed successfully")
            except Exception as e:
                logger.error(f"[sql_uploader] Error closing SQL connection: {e}")

    def __del__(self):
        """Destructor"""
        self.close()