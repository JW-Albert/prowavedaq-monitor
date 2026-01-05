#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ProWaveDAQ real-time data visualization system - main control program

Integrates all functional modules, providing a complete Web interface control, real-time data visualization, and data storage functionality.
"""

import os
import sys
import time
import threading
import queue
import configparser
import argparse
import csv
from loguru import logger
from datetime import datetime, timedelta
from typing import List, Optional, Dict
from flask import Flask, render_template, request, jsonify, send_from_directory

from prowavedaq import ProWaveDAQ
from csv_writer import CSVWriter
from sql_uploader import SQLUploader

# Set loguru logging
# Remove default handler, set统一的日志格式：[YYYY-MM-DD HH:MM:SS] [LEVEL] message content
logger.remove()
log_format = "[{time:YYYY-MM-DD HH:mm:ss}] [{level}] {message}"

# Add console output (INFO, DEBUG, TRACE, WARNING to stdout, ERROR to stderr)
logger.add(
    sys.stdout,
    format=log_format,
    level="TRACE",
    colorize=True,
    filter=lambda record: record["level"].name in ["INFO", "DEBUG", "TRACE", "WARNING"],
)
logger.add(sys.stderr, format=log_format, level="ERROR", colorize=True)

# Ensure logs directory exists, add file logging
os.makedirs("logs", exist_ok=True)
logger.add(
    "logs/loguru.log",
    format=log_format,
    rotation="10 MB",
    retention="7 days",
    level="TRACE",
    encoding="utf-8",
)

# Set Flask/Werkzeug logging level to ERROR (using loguru interceptor)
import logging

logging.getLogger("werkzeug").setLevel(logging.ERROR)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
os.chdir(PROJECT_ROOT)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

app = Flask(__name__, template_folder="templates", static_folder="static")

# Global variables and data structures
web_data_queue: "queue.Queue[List[float]]" = queue.Queue(maxsize=50000)
WEB_DOWNSAMPLE_RATIO = 25  # Frontend web downsampling ratio
csv_data_queue: "queue.Queue[List[float]]" = queue.Queue(maxsize=50000)
sql_data_queue: "queue.Queue[List[float]]" = queue.Queue(maxsize=50000)
is_collecting = False
data_lock = threading.Lock()

collection_thread: Optional[threading.Thread] = None
csv_writer_thread: Optional[threading.Thread] = None
sql_writer_thread: Optional[threading.Thread] = None

daq_instance: Optional[ProWaveDAQ] = None
csv_writer_instance: Optional[CSVWriter] = None
sql_uploader_instance: Optional[SQLUploader] = None

data_counter = 0
collection_start_time: Optional[datetime] = None
current_sample_rate: int = 7812

target_size = 0
current_data_size = 0
sql_target_size = 0
sql_current_data_size = 0
sql_enabled = False
sql_config: Dict[str, str] = {}
sql_upload_interval = 0
sql_temp_dir = None
sql_current_temp_file = None
sql_temp_file_lock = threading.Lock()
sql_sample_count = 0
sql_start_time: Optional[datetime] = None


def update_realtime_data(data: List[float]) -> None:
    """
    Update real-time data (downsampling for Web display)

    Args:
        data: Raw data array from DAQ device
    """
    global web_data_queue, WEB_DOWNSAMPLE_RATIO, data_counter

    # Handle queue overflow: remove oldest data if queue is full
    if web_data_queue.full():
        logger.trace("[main] Web data queue full, removing oldest entries")
        try:
            for _ in range(10):
                web_data_queue.get_nowait()
        except queue.Empty:
            pass

    channels = 3
    step = channels * WEB_DOWNSAMPLE_RATIO

    # Downsample data for web display (reduce data volume)
    downsampled_chunk = []
    for i in range(0, len(data), step):
        if i + channels <= len(data):
            downsampled_chunk.extend(data[i : i + channels])

    if downsampled_chunk:
        with data_lock:
            web_data_queue.put(downsampled_chunk)
            logger.trace(
                f"[main] Added {len(downsampled_chunk)} downsampled data points to web queue"
            )

    data_counter += len(data)


# Flask routes


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/files_page")
def files_page():
    return render_template("files.html")


@app.route("/data")
def get_data():
    """
    Frontend polling API - Returns real-time data for web visualization

    Returns:
        JSON response with data array, counter, sample rate, and collection status
    """
    global web_data_queue, current_sample_rate, is_collecting, data_counter, collection_start_time

    logger.trace("[main] Frontend polling for data")
    new_data = []
    with data_lock:
        while not web_data_queue.empty():
            try:
                chunk = web_data_queue.get_nowait()
                new_data.extend(chunk)
            except queue.Empty:
                break

    response_data = {
        "success": True,
        "data": new_data,
        "counter": data_counter,
        "sample_rate": current_sample_rate,
        "is_collecting": is_collecting,
    }

    if collection_start_time:
        response_data["start_time"] = collection_start_time.isoformat()

    logger.debug(
        f"[main] Returning {len(new_data)} data points to frontend (total counter: {data_counter})"
    )
    return jsonify(response_data)


@app.route("/status")
def get_status():
    """Restore status when page is refreshed"""
    global is_collecting, data_counter
    return jsonify(
        {"success": True, "is_collecting": is_collecting, "counter": data_counter}
    )


@app.route("/sql_config")
def get_sql_config():
    """
    Get SQL configuration from ini file

    Returns:
        JSON response with SQL server configuration
    """
    logger.debug("[main] Reading SQL configuration from ini file")
    try:
        ini_file_path = "API/sql.ini"
        config = configparser.ConfigParser()
        config.read(ini_file_path, encoding="utf-8")
        sql_config = {
            "enabled": False,
            "host": "localhost",
            "port": "3306",
            "user": "SQL_USER_PLACEHOLDER",
            "password": "SQL_PASSWORD_PLACEHOLDER",
            "database": "daq-prowavedaq-data",
        }
        if config.has_section("SQLServer"):
            sql_config["enabled"] = config.getboolean(
                "SQLServer", "enabled", fallback=False
            )
            sql_config["host"] = config.get("SQLServer", "host", fallback="localhost")
            sql_config["port"] = config.get("SQLServer", "port", fallback="3306")
            sql_config["user"] = config.get("SQLServer", "user", fallback="SQL_USER_PLACEHOLDER")
            sql_config["password"] = config.get(
                "SQLServer", "password", fallback="SQL_PASSWORD_PLACEHOLDER"
            )
            sql_config["database"] = config.get(
                "SQLServer", "database", fallback="daq-prowavedaq-data"
            )
        logger.debug(
            f"[main] SQL config loaded: enabled={sql_config['enabled']}, host={sql_config['host']}"
        )
        return jsonify({"success": True, "sql_config": sql_config})
    except Exception as e:
        logger.error(f"[main] Failed to read SQL configuration: {e}")
        return jsonify({"success": False, "message": str(e), "sql_config": {}})


@app.route("/config", methods=["GET", "POST"])
def config():
    """Configuration file management"""
    ini_dir = "API"
    prodaq_ini = os.path.join(ini_dir, "ProWaveDAQ.ini")
    csv_ini = os.path.join(ini_dir, "csv.ini")
    sql_ini = os.path.join(ini_dir, "sql.ini")

    if request.method == "POST":
        try:
            prodaq_config = configparser.ConfigParser()
            prodaq_config.read(prodaq_ini, encoding="utf-8")
            if not prodaq_config.has_section("ProWaveDAQ"):
                prodaq_config.add_section("ProWaveDAQ")
            prodaq_config.set(
                "ProWaveDAQ",
                "serialPort",
                request.form.get("prodaq_serialPort", "/dev/ttyUSB0"),
            )
            prodaq_config.set(
                "ProWaveDAQ", "baudRate", request.form.get("prodaq_baudRate", "3000000")
            )
            prodaq_config.set(
                "ProWaveDAQ",
                "sampleRate",
                request.form.get("prodaq_sampleRate", "7812"),
            )
            prodaq_config.set(
                "ProWaveDAQ", "slaveID", request.form.get("prodaq_slaveID", "1")
            )

            csv_config = configparser.ConfigParser()
            csv_config.read(csv_ini, encoding="utf-8")
            if not csv_config.has_section("DumpUnit"):
                csv_config.add_section("DumpUnit")
            csv_config.set("DumpUnit", "second", request.form.get("csv_second", "60"))

            sql_config = configparser.ConfigParser()
            sql_config.read(sql_ini, encoding="utf-8")
            if not sql_config.has_section("SQLServer"):
                sql_config.add_section("SQLServer")
            if not sql_config.has_section("DumpUnit"):
                sql_config.add_section("DumpUnit")
            sql_config.set(
                "SQLServer", "enabled", request.form.get("sql_enabled", "false")
            )
            sql_config.set(
                "SQLServer", "host", request.form.get("sql_host", "localhost")
            )
            sql_config.set("SQLServer", "port", request.form.get("sql_port", "3306"))
            sql_config.set(
                "SQLServer", "user", request.form.get("sql_user", "SQL_USER_PLACEHOLDER")
            )
            sql_config.set(
                "SQLServer",
                "password",
                request.form.get("sql_password", "SQL_PASSWORD_PLACEHOLDER"),
            )
            sql_config.set(
                "SQLServer",
                "database",
                request.form.get("sql_database", "daq-prowavedaq-data"),
            )
            sql_config.set("DumpUnit", "second", request.form.get("sql_second", "60"))

            with open(prodaq_ini, "w", encoding="utf-8") as f:
                prodaq_config.write(f)
            with open(csv_ini, "w", encoding="utf-8") as f:
                csv_config.write(f)
            with open(sql_ini, "w", encoding="utf-8") as f:
                sql_config.write(f)

            logger.info("[main] Configuration files updated successfully")
            logger.debug(
                f"[main] Updated ProWaveDAQ: {prodaq_ini}, CSV: {csv_ini}, SQL: {sql_ini}"
            )
            return jsonify({"success": True, "message": "Configuration file saved"})
        except Exception as e:
            logger.error(f"[main] Failed to update configuration: {e}")
            return jsonify({"success": False, "message": str(e)})

    # GET request - Retrieve current configuration
    logger.debug("[main] Retrieving current configuration")
    try:
        prodaq_config = configparser.ConfigParser()
        prodaq_config.read(prodaq_ini, encoding="utf-8")
        prodaq_data = {
            "serialPort": prodaq_config.get(
                "ProWaveDAQ", "serialPort", fallback="/dev/ttyUSB0"
            ),
            "baudRate": prodaq_config.get("ProWaveDAQ", "baudRate", fallback="3000000"),
            "sampleRate": prodaq_config.get(
                "ProWaveDAQ", "sampleRate", fallback="7812"
            ),
            "slaveID": prodaq_config.get("ProWaveDAQ", "slaveID", fallback="1"),
        }

        csv_config = configparser.ConfigParser()
        csv_config.read(csv_ini, encoding="utf-8")
        csv_data = {"second": csv_config.get("DumpUnit", "second", fallback="60")}

        sql_config_parser = configparser.ConfigParser()
        sql_config_parser.read(sql_ini, encoding="utf-8")
        sql_data = {
            "enabled": (
                sql_config_parser.getboolean("SQLServer", "enabled", fallback=False)
                if sql_config_parser.has_section("SQLServer")
                else False
            ),
            "host": (
                sql_config_parser.get("SQLServer", "host", fallback="localhost")
                if sql_config_parser.has_section("SQLServer")
                else "localhost"
            ),
            "port": (
                sql_config_parser.get("SQLServer", "port", fallback="3306")
                if sql_config_parser.has_section("SQLServer")
                else "3306"
            ),
            "user": (
                sql_config_parser.get("SQLServer", "user", fallback="root")
                if sql_config_parser.has_section("SQLServer")
                else "root"
            ),
            "password": (
                sql_config_parser.get("SQLServer", "password", fallback="")
                if sql_config_parser.has_section("SQLServer")
                else ""
            ),
            "database": (
                sql_config_parser.get(
                    "SQLServer", "database", fallback="daq-prowavedaq-data"
                )
                if sql_config_parser.has_section("SQLServer")
                else "daq-prowavedaq-data"
            ),
            "sql_second": (
                sql_config_parser.get("DumpUnit", "second", fallback="60")
                if sql_config_parser.has_section("DumpUnit")
                else "60"
            ),
        }

        logger.debug("[main] Successfully retrieved configuration")
        return render_template(
            "config.html", prodaq_data=prodaq_data, csv_data=csv_data, sql_data=sql_data
        )
    except Exception as e:
        logger.error(f"[main] Failed to retrieve configuration: {e}")
        return render_template("config.html", prodaq_data={}, csv_data={}, sql_data={})


@app.route("/start", methods=["POST"])
def start_collection():
    """Start data collection"""
    global is_collecting, collection_thread, csv_writer_thread, sql_writer_thread
    global daq_instance, csv_writer_instance, sql_uploader_instance
    global target_size, current_data_size, data_counter
    global sql_target_size, sql_current_data_size, sql_enabled, sql_config
    global sql_upload_interval, sql_temp_dir, sql_current_temp_file
    global sql_start_time, sql_sample_count
    global csv_data_queue, sql_data_queue, web_data_queue
    global collection_start_time, current_sample_rate

    if is_collecting:
        logger.error("[main] Collection is already running")
        return jsonify(
            {"success": False, "message": "Data collection is already running"}
        )

    try:
        data = request.get_json()
        label = data.get("label", "") if data else ""
        csv_enabled = data.get("csv_enabled", True) if data else True

        if not label:
            logger.error("[main] No label provided")
            return jsonify({"success": False, "message": "Please provide data label"})

        logger.info(f"[main] Starting data collection with label: '{label}'")
        logger.debug(
            f"[main] Request parameters - CSV enabled: {csv_enabled}, SQL enabled: {sql_enabled if 'sql_enabled' in (data or {}) else 'not specified'}"
        )

        # Clear all data queues and reset counters
        with data_lock:
            with web_data_queue.mutex:
                web_data_queue.queue.clear()
            with csv_data_queue.mutex:
                csv_data_queue.queue.clear()
            with sql_data_queue.mutex:
                sql_data_queue.queue.clear()

            data_counter = 0
            current_data_size = 0
            sql_current_data_size = 0
            collection_start_time = datetime.now()
            sql_sample_count = 0
            sql_start_time = None

        # Load CSV configuration
        csv_ini_path = "API/csv.ini"
        csv_config = configparser.ConfigParser()
        csv_config.read(csv_ini_path, encoding="utf-8")
        save_unit = (
            csv_config.getint("DumpUnit", "second", fallback=5)
            if csv_config.has_section("DumpUnit")
            else 5
        )
        logger.debug(f"[main] CSV save unit: {save_unit} seconds")

        # Load SQL configuration
        sql_ini_file_path = "API/sql.ini"
        sql_config_parser = configparser.ConfigParser()
        sql_config_parser.read(sql_ini_file_path, encoding="utf-8")

        sql_upload_interval = 0
        if sql_config_parser.has_section("DumpUnit"):
            sql_upload_interval = sql_config_parser.getint(
                "DumpUnit", "second", fallback=0
            )
        if sql_upload_interval <= 0:
            sql_upload_interval = save_unit

        sql_enabled_ini = (
            sql_config_parser.getboolean("SQLServer", "enabled", fallback=False)
            if sql_config_parser.has_section("SQLServer")
            else False
        )
        sql_config_ini = {
            "host": "localhost",
            "port": "3306",
            "user": "SQL_USER_PLACEHOLDER",
            "password": "SQL_PASSWORD_PLACEHOLDER",
            "database": "daq-prowavedaq-data",
        }

        if sql_config_parser.has_section("SQLServer"):
            sql_config_ini["host"] = sql_config_parser.get(
                "SQLServer", "host", fallback="localhost"
            )
            sql_config_ini["port"] = sql_config_parser.get(
                "SQLServer", "port", fallback="3306"
            )
            sql_config_ini["user"] = sql_config_parser.get(
                "SQLServer", "user", fallback="SQL_USER_PLACEHOLDER"
            )
            sql_config_ini["password"] = sql_config_parser.get(
                "SQLServer", "password", fallback="SQL_PASSWORD_PLACEHOLDER"
            )
            sql_config_ini["database"] = sql_config_parser.get(
                "SQLServer", "database", fallback="daq-prowavedaq-data"
            )

        if data and "sql_enabled" in data:
            sql_enabled = data.get("sql_enabled", False)
            if sql_enabled:
                sql_config = {
                    "host": data.get("sql_host", sql_config_ini["host"]),
                    "port": data.get("sql_port", sql_config_ini["port"]),
                    "user": data.get("sql_user", sql_config_ini["user"]),
                    "password": data.get("sql_password", sql_config_ini["password"]),
                    "database": data.get("sql_database", sql_config_ini["database"]),
                }
            else:
                sql_config = sql_config_ini.copy()
        else:
            sql_enabled = sql_enabled_ini
            sql_config = sql_config_ini.copy()

        # Initialize DAQ device
        logger.debug("[main] Initializing ProWaveDAQ device")
        daq_instance = ProWaveDAQ()
        daq_instance.init_devices("API/ProWaveDAQ.ini")
        sample_rate = daq_instance.get_sample_rate()
        current_sample_rate = sample_rate
        channels = 3
        logger.debug(
            f"[main] DAQ initialized - Sample rate: {sample_rate} Hz, Channels: {channels}"
        )

        # Calculate target buffer sizes based on save intervals
        expected_samples_per_second = sample_rate * channels
        target_size = save_unit * expected_samples_per_second
        sql_target_size = sql_upload_interval * expected_samples_per_second
        logger.debug(
            f"[main] Buffer sizes - CSV target: {target_size}, SQL target: {sql_target_size}"
        )

        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        folder = f"{timestamp}_{label}"
        output_path = os.path.join(PROJECT_ROOT, "output", "ProWaveDAQ", folder)

        # Initialize CSV writer if enabled
        csv_writer_instance = None
        if csv_enabled:
            os.makedirs(output_path, exist_ok=True)
            logger.debug(f"[main] Created output directory: {output_path}")
            csv_writer_instance = CSVWriter(channels, output_path, label, sample_rate)
            logger.debug(f"[main] CSV writer initialized for label: {label}")

        sql_uploader_instance = None
        sql_temp_dir = None
        sql_current_temp_file = None
        sql_start_time = datetime.now()

        # Initialize SQL uploader if enabled
        if sql_enabled:
            try:
                logger.debug(
                    f"[main] Initializing SQL uploader with config: host={sql_config.get('host')}, database={sql_config.get('database')}"
                )
                # Create output directory if CSV is disabled (needed for SQL temp files)
                if not csv_enabled:
                    os.makedirs(output_path, exist_ok=True)
                    logger.debug(
                        f"[main] Created output directory for SQL: {output_path}"
                    )

                sql_uploader_instance = SQLUploader(channels, label, sql_config)
                sql_temp_dir = os.path.join(output_path, ".sql_temp")
                os.makedirs(sql_temp_dir, exist_ok=True)
                logger.debug(f"[main] Created SQL temp directory: {sql_temp_dir}")

                # Create initial temp file for SQL data
                temp_timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
                sql_current_temp_file = os.path.join(
                    sql_temp_dir, f"{temp_timestamp}_sql_temp.csv"
                )
                with open(
                    sql_current_temp_file, "w", newline="", encoding="utf-8"
                ) as f:
                    csv.writer(f).writerow(
                        ["Timestamp", "Channel_1(X)", "Channel_2(Y)", "Channel_3(Z)"]
                    )
                logger.debug(
                    f"[main] Created initial SQL temp file: {os.path.basename(sql_current_temp_file)}"
                )
            except Exception as e:
                logger.error(f"[main] Failed to initialize SQL uploader: {e}")
                return jsonify(
                    {
                        "success": False,
                        "message": f"SQL uploader initialization failed: {str(e)}",
                    }
                )

        # Start all worker threads
        is_collecting = True
        logger.info("[main] Data collection is now running")

        # Start main collection thread
        collection_thread = threading.Thread(target=collection_loop, daemon=True)
        collection_thread.start()
        logger.debug("[main] Collection thread started")

        # Start CSV writer thread if enabled
        if csv_writer_instance:
            csv_writer_thread = threading.Thread(target=csv_writer_loop, daemon=True)
            csv_writer_thread.start()
            logger.debug("[main] CSV writer thread started")

        # Start SQL writer thread if enabled
        if sql_uploader_instance and sql_enabled:
            sql_writer_thread = threading.Thread(target=sql_writer_loop, daemon=True)
            sql_writer_thread.start()
            logger.debug("[main] SQL writer thread started")

        # Start DAQ device reading
        daq_instance.start_reading()
        logger.info("[main] DAQ device started reading data")
        return jsonify(
            {
                "success": True,
                "message": f"Data collection started (Rate: {sample_rate}Hz)",
            }
        )

    except Exception as e:
        is_collecting = False
        logger.error(f"[main] Start failed: {e}")
        logger.error(f"[main] Failed to start collection: {e}")
        return jsonify({"success": False, "message": f"Start failed: {str(e)}"})


@app.route("/stop", methods=["POST"])
def stop_collection():
    """Stop data collection"""
    global is_collecting, collection_thread, daq_instance, collection_start_time

    if not is_collecting:
        logger.error("[main] Collection is not running")
        return jsonify({"success": False, "message": "Data collection is not running"})

    try:
        logger.debug("[main] Stopping DAQ device")
        if daq_instance:
            daq_instance.stop_reading()
            logger.info("[main] DAQ device stopped reading")

        is_collecting = False
        collection_start_time = None
        logger.debug("[main] Collection flag set to False, starting cleanup")

        # Start cleanup thread to finalize remaining data
        cleanup_thread = threading.Thread(target=finalize_upload, daemon=True)
        cleanup_thread.start()
        logger.debug("[main] Cleanup thread started")
        return jsonify({"success": True, "message": "Data collection stopped"})

    except Exception as e:
        logger.error(f"[main] Failed to stop collection: {e}")
        return jsonify({"success": False, "message": f"Stop failed: {str(e)}"})


@app.route("/files")
def list_files():
    """List files and directories"""
    try:
        path = request.args.get("path", "")
        base_path = os.path.join(PROJECT_ROOT, "output", "ProWaveDAQ")
        if path:
            full_path = os.path.normpath(os.path.join(base_path, path))
            if not full_path.startswith(os.path.abspath(base_path)):
                return jsonify({"success": False})
        else:
            full_path = base_path

        if not os.path.exists(full_path):
            return jsonify({"success": False})

        items = []
        for item in sorted(os.listdir(full_path)):
            p = os.path.join(full_path, item)
            rp = os.path.join(path, item).replace("\\", "/") if path else item
            if os.path.isdir(p):
                items.append({"name": item, "type": "directory", "path": rp})
            else:
                items.append(
                    {
                        "name": item,
                        "type": "file",
                        "path": rp,
                        "size": os.path.getsize(p),
                    }
                )
        return jsonify({"success": True, "items": items, "current_path": path})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route("/download")
def download_file():
    """Download file"""
    try:
        path = request.args.get("path", "")
        if not path:
            logger.error("[main] No path provided")
            return jsonify({"success": False})

        base_path = os.path.join(PROJECT_ROOT, "output", "ProWaveDAQ")
        full_path = os.path.normpath(os.path.join(base_path, path))

        if not full_path.startswith(os.path.abspath(base_path)):
            logger.error("[main] Invalid path")
            return jsonify({"success": False})

        if not os.path.exists(full_path) or os.path.isdir(full_path):
            logger.error("[main] File not found")
            return jsonify({"success": False})

        logger.debug(f"[main] Downloading file: {os.path.basename(full_path)}")
        return send_from_directory(
            os.path.dirname(full_path), os.path.basename(full_path), as_attachment=True
        )
    except Exception as e:
        logger.error(f"[main] Failed to download file: {e}")
        return jsonify({"success": False})


# Background worker functions


def finalize_upload():
    """
    Cleanup after stopping and remaining data upload

    This function waits for all worker threads to finish processing remaining data,
    then uploads any remaining SQL temp files and closes all resources.
    """
    global collection_thread, csv_writer_thread, sql_writer_thread
    global csv_data_queue, sql_data_queue
    global sql_uploader_instance, sql_enabled, sql_temp_dir, sql_current_temp_file
    global csv_writer_instance

    logger.debug("[main] Starting cleanup process")

    # Wait for collection thread to finish
    if collection_thread and collection_thread.is_alive():
        logger.debug("[main] Waiting for collection thread to finish")
        collection_thread.join(timeout=2.0)

    # Wait for CSV writer thread to process remaining data
    if csv_writer_thread and csv_writer_thread.is_alive():
        logger.debug("[main] Waiting for CSV writer thread to finish")
        start_t = time.time()
        while not csv_data_queue.empty() and (time.time() - start_t < 5):
            time.sleep(0.1)
        logger.debug(f"[main] CSV queue remaining items: {csv_data_queue.qsize()}")

    # Wait for SQL writer thread to process remaining data
    if sql_writer_thread and sql_writer_thread.is_alive():
        logger.debug("[main] Waiting for SQL writer thread to finish")
        start_t = time.time()
        while not sql_data_queue.empty() and (time.time() - start_t < 5):
            time.sleep(0.1)
        logger.debug(f"[main] SQL queue remaining items: {sql_data_queue.qsize()}")

    time.sleep(0.5)  # Brief pause to ensure all operations complete

    if sql_uploader_instance and sql_enabled and sql_temp_dir:
        try:
            with sql_temp_file_lock:
                current_temp = sql_current_temp_file

            if current_temp and os.path.exists(current_temp):
                if csv_writer_instance:
                    csv_filename = csv_writer_instance.get_current_filename()
                    if csv_filename:
                        table_name = csv_filename
                    else:
                        table_name = None
                else:
                    table_name = None

                if sql_uploader_instance.upload_from_csv_file(current_temp, table_name):
                    try:
                        os.remove(current_temp)
                        logger.info(
                            f"[main] Successfully uploaded and deleted temp file: {os.path.basename(current_temp)}"
                        )
                    except Exception as e:
                        logger.warning(f"[main] Failed to delete temp file: {e}")
                        logger.error(f"[main] Failed to delete temp file: {e}")
                else:
                    logger.error(
                        f"[main] Stopped and uploaded temp file failed: {os.path.basename(current_temp)}"
                    )
                    logger.error(
                        f"[main] Failed to upload temp file: {os.path.basename(current_temp)}"
                    )
            if os.path.exists(sql_temp_dir):
                temp_files = [
                    f for f in os.listdir(sql_temp_dir) if f.endswith("_sql_temp.csv")
                ]
                for temp_file in temp_files:
                    temp_file_path = os.path.join(sql_temp_dir, temp_file)
                    if os.path.exists(temp_file_path):
                        if csv_writer_instance:
                            csv_filename = csv_writer_instance.get_current_filename()
                            if csv_filename:
                                table_name = csv_filename
                            else:
                                table_name = None
                        else:
                            table_name = None

                        if sql_uploader_instance.upload_from_csv_file(
                            temp_file_path, table_name
                        ):
                            try:
                                os.remove(temp_file_path)
                                logger.debug(
                                    f"[main] Uploaded and deleted temp file: {temp_file}"
                                )
                            except Exception as e:
                                logger.warning(
                                    f"[main] Failed to delete temp file: {e}"
                                )
                        else:
                            logger.error(
                                f"[main] Stopped and uploaded temp file failed: {temp_file}"
                            )

                try:
                    if not os.listdir(sql_temp_dir):
                        os.rmdir(sql_temp_dir)
                except:
                    pass

        except Exception as e:
            logger.warning(f"[main] Error cleaning SQL temp files: {e}")

    if csv_writer_instance:
        csv_writer_instance.close()

    if sql_uploader_instance:
        sql_uploader_instance.close()

    logger.info("[main] All resources have been safely closed")


def collection_loop():
    """
    Data collection main loop

    Continuously reads data from DAQ device and distributes it to:
    - Web display queue (downsampled)
    - CSV writer queue (if enabled)
    - SQL writer queue (if enabled)
    """
    global is_collecting, daq_instance, csv_data_queue, sql_data_queue
    global csv_writer_instance, sql_uploader_instance, sql_enabled

    logger.debug("[main] Collection loop started")
    loop_count = 0

    while is_collecting:
        try:
            data = daq_instance.get_data()

            # Process all available data chunks
            while data and len(data) > 0:
                # Update web display (with downsampling)
                update_realtime_data(data)

                # Send to CSV writer queue
                if csv_writer_instance:
                    try:
                        csv_data_queue.put(data.copy(), block=False)
                        logger.trace(f"[main] Added {len(data)} points to CSV queue")
                    except queue.Full:
                        logger.warning("[main] CSV queue full, data may be lost")

                # Send to SQL writer queue
                if sql_uploader_instance and sql_enabled:
                    try:
                        sql_data_queue.put(data.copy(), block=False)
                        logger.trace(f"[main] Added {len(data)} points to SQL queue")
                    except queue.Full:
                        logger.warning("[main] SQL queue full, data may be lost")

                data = daq_instance.get_data()

            # Log loop status periodically (every 1000 iterations)
            loop_count += 1
            if loop_count % 1000 == 0:
                logger.debug(
                    f"[main] Loop running (iteration {loop_count}), queues - CSV: {csv_data_queue.qsize()}, SQL: {sql_data_queue.qsize()}"
                )

            time.sleep(0.01)  # Small delay to prevent CPU spinning

        except Exception as e:
            logger.error(f"[main] Error in collection loop: {e}")
            time.sleep(0.1)  # Longer delay on error

    logger.debug("[main] Collection loop stopped")


def csv_writer_loop():
    """
    CSV writer loop

    Reads data from CSV queue and writes to CSV files.
    Automatically splits files when target size is reached.
    """
    global is_collecting, csv_writer_instance, sql_uploader_instance, sql_enabled
    global target_size, current_data_size, csv_data_queue

    logger.debug("[main] CSV writer loop started")
    channels = 3
    files_created = 0

    while is_collecting or not csv_data_queue.empty():
        try:
            try:
                data = csv_data_queue.get(timeout=1.0)
            except queue.Empty:
                continue

            data_size = len(data)
            current_data_size += data_size
            logger.trace(
                f"[main] Processing {data_size} data points, current size: {current_data_size}/{target_size}"
            )

            if current_data_size < target_size:
                # Add data to current file
                csv_writer_instance.add_data_block(data)
            else:
                # File size limit reached, split to new file
                data_actual_size = data_size
                empty_space = target_size - (current_data_size - data_actual_size)
                empty_space = (empty_space // channels) * channels

                while current_data_size >= target_size:
                    batch = data[:empty_space]
                    csv_writer_instance.add_data_block(batch)
                    csv_writer_instance.update_filename()
                    files_created += 1
                    logger.debug(
                        f"[main] Created new CSV file #{files_created}, filename: {csv_writer_instance.get_current_filename()}"
                    )

                    # Create corresponding SQL table if SQL is enabled
                    if sql_uploader_instance and sql_enabled:
                        csv_filename = (
                            csv_writer_instance.get_current_filename()
                            if csv_writer_instance
                            else None
                        )
                        if csv_filename:
                            if sql_uploader_instance.create_table(csv_filename):
                                logger.debug(
                                    f"[main] SQL table created for CSV: {csv_filename}"
                                )
                            else:
                                logger.warning(
                                    f"[main] SQL table creation failed for CSV: {csv_filename}"
                                )

                    current_data_size -= target_size

                    if empty_space < data_actual_size:
                        data = data[empty_space:]
                        data_actual_size = len(data)
                        empty_space = target_size
                        empty_space = (empty_space // channels) * channels
                    else:
                        break

                pending = data_actual_size
                if pending:
                    csv_writer_instance.add_data_block(data)
                    current_data_size = pending
                else:
                    current_data_size = 0

            csv_data_queue.task_done()

        except Exception as e:
            logger.error(f"[main] Error in CSV writer loop: {e}")
            time.sleep(0.1)

    logger.debug(
        f"[main] CSV writer loop stopped, total files created: {files_created}"
    )


def sql_writer_loop():
    """
    SQL writer loop

    Reads data from SQL queue, writes to temporary CSV files,
    and uploads to SQL server when file size limit is reached.
    """
    global is_collecting, sql_uploader_instance, sql_enabled, sql_current_temp_file
    global sql_target_size, sql_current_data_size, sql_sample_count, sql_start_time
    global sql_data_queue, csv_writer_instance, daq_instance

    logger.debug("[main] SQL writer loop started")
    channels = 3

    # Determine sample rate from CSV writer or DAQ instance
    sample_rate = 7812
    if csv_writer_instance:
        sample_rate = csv_writer_instance.sample_rate
    elif daq_instance:
        try:
            sample_rate = daq_instance.get_sample_rate()
        except:
            pass
    logger.debug(f"[main] Using sample rate: {sample_rate} Hz")

    # Initialize SQL start time if not set
    if sql_start_time is None:
        sql_start_time = datetime.now()
        sql_sample_count = 0
        sql_current_data_size = 0
        logger.debug(f"[main] Initialized SQL start time: {sql_start_time}")

    upload_count = 0
    while is_collecting or not sql_data_queue.empty():
        try:
            try:
                sql_data = sql_data_queue.get(timeout=1.0)
                logger.trace(f"[main] Retrieved {len(sql_data)} data points from queue")
            except queue.Empty:
                # Check if we need to upload remaining data when queue is empty
                if sql_current_data_size > 0:
                    logger.debug(
                        f"[main] Queue empty, checking if upload needed (current size: {sql_current_data_size})"
                    )
                    _upload_temp_file_if_needed()
                continue

            if not sql_current_temp_file:
                logger.warning("[main] No temp file available, skipping data")
                continue

            remaining_data = sql_data

            while len(remaining_data) > 0:
                remaining_space = sql_target_size - sql_current_data_size

                if remaining_space <= 0:
                    if not _upload_temp_file_if_needed():
                        sql_sample_count = _write_to_temp_file(
                            remaining_data,
                            sample_rate,
                            sql_start_time,
                            sql_sample_count,
                        )
                        sql_current_data_size += len(remaining_data)
                        break
                    remaining_space = sql_target_size - sql_current_data_size

                write_size = min(len(remaining_data), remaining_space)
                write_size = (write_size // channels) * channels

                if write_size > 0:
                    data_to_write = remaining_data[:write_size]
                    sql_sample_count = _write_to_temp_file(
                        data_to_write, sample_rate, sql_start_time, sql_sample_count
                    )
                    sql_current_data_size += write_size
                    logger.trace(
                        f"[main] Wrote {write_size} points to temp file, current size: {sql_current_data_size}/{sql_target_size}"
                    )

                    remaining_data = remaining_data[write_size:]

                    # Check if we need to upload when target size is reached
                    if sql_current_data_size >= sql_target_size:
                        if _upload_temp_file_if_needed():
                            upload_count += 1
                            logger.debug(f"[main] Uploaded temp file #{upload_count}")
                        else:
                            break
                else:
                    if not _upload_temp_file_if_needed():
                        sql_sample_count = _write_to_temp_file(
                            remaining_data,
                            sample_rate,
                            sql_start_time,
                            sql_sample_count,
                        )
                        sql_current_data_size += len(remaining_data)
                        break

            sql_data_queue.task_done()

        except Exception as e:
            logger.error(f"[main] Error in SQL writer loop: {e}")
            time.sleep(0.1)

    logger.debug(f"[main] SQL writer loop stopped, total uploads: {upload_count}")


def _create_new_temp_file() -> Optional[str]:
    """
    Create new temporary CSV file for SQL data

    Returns:
        Path to the new temp file, or None if creation failed
    """
    global sql_temp_dir, sql_current_temp_file

    if not sql_temp_dir:
        logger.warning("[main] SQL temp directory not set")
        return None

    try:
        temp_timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        temp_filename = f"{temp_timestamp}_sql_temp.csv"
        new_temp_file = os.path.join(sql_temp_dir, temp_filename)

        # Create file with CSV header
        with open(new_temp_file, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(
                ["Timestamp", "Channel_1(X)", "Channel_2(Y)", "Channel_3(Z)"]
            )

        with sql_temp_file_lock:
            sql_current_temp_file = new_temp_file

        logger.debug(f"[main] Created new SQL temp file: {temp_filename}")
        return new_temp_file
    except Exception as e:
        logger.error(f"[main] Failed to create new temp file: {e}")
        return None


def _write_to_temp_file(
    data: List[float], sample_rate: int, start_time: datetime, sample_count: int
) -> int:
    """
    Write data to temporary CSV file with timestamps

    Args:
        data: Data array to write
        sample_rate: Sample rate in Hz
        start_time: Collection start time
        sample_count: Current sample count

    Returns:
        Updated sample count after writing
    """
    global sql_current_temp_file

    if not sql_current_temp_file or not os.path.exists(sql_current_temp_file):
        logger.warning("[main] Temp file not available")
        return sample_count

    try:
        with sql_temp_file_lock:
            current_file = sql_current_temp_file
            if not current_file or not os.path.exists(current_file):
                return sample_count

            rows_written = 0
            with open(current_file, "a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                channels = 3
                sample_interval = 1.0 / sample_rate
                current_count = sample_count

                # Write data in chunks of 3 (one sample per channel)
                for i in range(0, len(data), channels):
                    elapsed_time = current_count * sample_interval
                    timestamp = start_time + timedelta(seconds=elapsed_time)

                    row = [timestamp.isoformat()]
                    for j in range(channels):
                        if i + j < len(data):
                            row.append(data[i + j])
                        else:
                            row.append(0.0)  # Pad with zero if data incomplete

                    writer.writerow(row)
                    current_count += 1
                    rows_written += 1

            logger.trace(f"[main] Wrote {rows_written} rows to temp file")
            return current_count
    except Exception as e:
        logger.error(f"[main] Failed to write to temp file: {e}")
        return sample_count


def _upload_temp_file_if_needed():
    """
    Check if temp file has reached target size and upload to SQL server if needed

    Returns:
        True if upload was successful, False otherwise
    """
    global sql_uploader_instance, sql_current_temp_file, sql_temp_dir, csv_writer_instance
    global sql_current_data_size, sql_target_size, sql_sample_count, sql_start_time

    if not sql_uploader_instance or not sql_current_temp_file:
        logger.trace("[main] Uploader or temp file not available")
        return False

    if sql_current_data_size < sql_target_size:
        logger.trace(
            f"[main] Size not reached yet: {sql_current_data_size}/{sql_target_size}"
        )
        return False

    logger.debug(
        f"[main] Target size reached ({sql_current_data_size}/{sql_target_size}), preparing upload"
    )

    with sql_temp_file_lock:
        temp_file_to_upload = sql_current_temp_file

    if not temp_file_to_upload or not os.path.exists(temp_file_to_upload):
        logger.warning("[main] Temp file does not exist")
        return False

    try:
        current_data_size_before_upload = sql_current_data_size

        # Determine table name from CSV filename if available
        if csv_writer_instance:
            csv_filename = csv_writer_instance.get_current_filename()
            table_name = csv_filename if csv_filename else None
        else:
            table_name = None

        logger.debug(
            f"[main] Uploading temp file: {os.path.basename(temp_file_to_upload)}, table: {table_name}"
        )

        if sql_uploader_instance.upload_from_csv_file(temp_file_to_upload, table_name):
            try:
                os.remove(temp_file_to_upload)
                logger.info(
                    f"[main] Successfully uploaded and deleted temp file: {os.path.basename(temp_file_to_upload)}"
                )
            except Exception as e:
                logger.warning(f"[main] Failed to delete temp file after upload: {e}")

            # Create new temp file for remaining data
            _create_new_temp_file()

            # Calculate excess data that didn't fit in target size
            excess_data_size = current_data_size_before_upload - sql_target_size
            sql_current_data_size = excess_data_size

            if excess_data_size > 0:
                excess_rows = excess_data_size // 3
                logger.debug(
                    f"[main] Carrying over {excess_rows} rows ({excess_data_size} data points) to new temp file"
                )

            return True
        else:
            logger.error(
                f"[main] Failed to upload temp file: {os.path.basename(temp_file_to_upload)}"
            )
            return False

    except Exception as e:
        logger.error(f"[main] Error during upload: {e}")
        return False


# Main program entry


def run_flask_server(port: int = 8080):
    """
    Start Flask web server

    Args:
        port: Port number to listen on (default: 8080)
    """
    logger.debug(f"[main] Starting Flask server on port {port}")
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)


def main():
    """
    Main entry point for ProWaveDAQ data collection system

    Initializes the system, starts Flask web server, and runs the main loop.
    """
    parser = argparse.ArgumentParser(description="ProWaveDAQ Data Collection System")
    parser.add_argument(
        "-p", "--port", type=int, default=8080, help="Web server port (default: 8080)"
    )
    args = parser.parse_args()

    logger.info("=" * 60)
    logger.info(f"ProWaveDAQ Data Collection System Started")
    logger.info(f"Web Interface: http://0.0.0.0:{args.port}/")
    logger.info(f"Log Level: TRACE (all logs will be saved to logs/loguru.log)")
    logger.info("=" * 60)

    # Start Flask web server in background thread
    flask_thread = threading.Thread(
        target=run_flask_server, args=(args.port,), daemon=True
    )
    flask_thread.start()
    logger.debug("[main] Flask server thread started")

    try:
        # Main loop - keep process alive
        logger.debug("[main] Entering main loop")
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("[main] Shutdown signal received (Ctrl+C)")
        logger.info("[main] Stopping data collection and cleaning up...")
        stop_collection()
        logger.info("[main] System shutdown complete")
        sys.exit(0)


if __name__ == "__main__":
    main()
