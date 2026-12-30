# Changelog

> **Multi-language Version / 多語言版本**  
> [中文版本 (CHANGELOG.md)](CHANGELOG.md) | [English Version (CHANGELOG_EN.md)](CHANGELOG_EN.md)

## Version 9.0.0 (2026-01-06)

### Major Update: Logging System Refactoring
- **Migration to loguru**: Completely removed custom `logger.py` module, switched to `loguru` as unified logging system
  - All modules directly use `loguru`'s `logger` object
  - Provides more powerful logging functionality and better performance
  - Supports five log levels: TRACE, DEBUG, INFO, WARNING, ERROR
- **Unified Log Labels**: All log messages uniformly use `[module_name]` format labels
  - `[main]` - Main program related logs
  - `[prowavedaq]` - DAQ device communication logs
  - `[csv_writer]` - CSV writer logs
  - `[sql_uploader]` - SQL uploader logs
  - Facilitates filtering and tracking logs for specific modules
- **Logging Configuration Optimization**:
  - Console output: INFO, DEBUG, WARNING, TRACE to stdout, ERROR to stderr
  - File output: All levels (TRACE and above) logged to `logs/loguru.log`
  - Automatic log rotation: 10 MB size limit, retention 7 days
  - Unified time format: `[YYYY-MM-DD HH:MM:SS] [LEVEL] [Module Name] Message content`

### Logging Enhancements
- **Added TRACE Level Logging**: For tracking function entry/exit and detailed data processing flow
- **Added DEBUG Level Logging**: For recording configuration reading, connection status, performance metrics, and other debugging information
- **Log Level Adjustments**: Adjusted less important INFO messages to DEBUG or TRACE
  - Configuration read success → DEBUG
  - Directory creation → DEBUG
  - Thread startup → DEBUG
  - File download → DEBUG
  - Temporary file operations → DEBUG
- **Retained Important INFO Messages**:
  - System startup/shutdown
  - Start/stop data collection
  - DAQ device status changes
  - Important errors

### Code Improvements
- **Complete Comments**: Added clear docstrings and necessary comments for all functions
- **Log Coverage**: All key functions and data processing flows have appropriate level logging added
- **Error Handling**: Improved error message logging, includes more context information

### Dependency Updates
- Added `loguru>=0.7.3` dependency package
- Removed custom `logger.py` module

### Backward Compatibility
- Log format maintains consistent style, easy to read and filter
- All functionality remains unchanged, only logging system improved

## Version 8.1.0 (2025-12-22)

### ProWaveDAQ Module High-Speed Optimization (High Performance / Zero Latency)
- Implemented smart read logic: Use Data Header to update remaining count, no longer query Size every time
  - Added `cached_buffer_size` local cache mechanism, reduces Modbus communication traffic (estimated at 50%; no measurement is recorded in this repository)
  - Headers read back automatically update local count, only query hardware when count is 0
  - Significantly improves communication efficiency, reduces latency
- Added startup automatic flush function (Hardware Buffer Flush)
  - Automatically drains old data accumulated in sensor on startup (maximum flush 500 packets, approximately 60,000 data points)
  - Avoids latency issues caused by large data accumulation in sensor
  - Ensures system enters real-time mode immediately after startup
- Removed all unnecessary sleep, maximize RS485 bandwidth
  - Only use 0.001 second brief rest when buffer is empty, avoid CPU 100%
  - High-speed mode: Full power reading, no time wasted
- Queue capacity expansion: Increased from 5000 to 50000, reduces data loss risk
- Error handling improvement: Reset local count on read failure, ensure data consistency

### CSV Writer Module High-Performance Optimization (Performance & Integrity Fix)
- Solved IO bottleneck: Removed mechanism of flushing every data point, changed to periodic flush
  - Added time-based flush mechanism: Force flush to disk only once per second
  - Significantly reduces disk write count, improves write performance
- Enabled file buffering: Set 128KB buffer (`buffering=131072`)
  - Reduces system call count, improves overall IO performance
- Batch write optimization: Use `writerows()` instead of `writerow()` in loop
  - Write multiple rows at once, much faster than row-by-row writing
- Time precision improvement: Retain microsecond-level timestamps
  - Timestamp format changed to `'%Y-%m-%d %H:%M:%S.%f'`, includes microsecond precision
- Data integrity guarantee: Use `os.fsync()` in `update_filename()` and `close()`
  - Ensures data is actually written to physical disk, avoid data loss

### Performance Improvements
- Modbus communication efficiency improved (smart read logic; estimated at 50%, no measurement is recorded in this repository)
- CSV write performance significantly improved (reduced flush count and system calls)
- System enters real-time mode immediately after startup (automatic old data flush)
- Reduced data loss risk (queue capacity expansion)

## Version 8.0.2 (2025-12-22)
- **Fixed**: SQL database timestamp not displaying to milliseconds
  - Modified sql_uploader.py code table creation section.

## Version 8.0.1 (2025-12-22)
- **Optimization**: Folder creation logic improvement
  - Only create output folder when CSV or SQL is enabled
  - Avoid creating empty folders when file storage not needed
  - If SQL enabled but CSV not enabled, also create folder to store SQL temporary files

## Version 8.0.0 (2025-12-22) - ProWaveDAQ Module
- **Major Update**: Follow manufacturer manual specifications
  - Based on manufacturer manual RS485_ModbusRTU通訊說明_PwDAQ.pdf Page 5 specifications
  - Use FC04 (Read Input Registers)
  - Start address is 0x02 (Raw data FIFO buffer size)
  - Read architecture: [Size(1 word)] + [Data(N words)]
  - Read complete packet from 0x02 in one read (including Header + Data)
  - Packet parsing: `raw_packet[0]` is Header (remaining size), `raw_packet[1:]` is actual data
- **Optimization**: Read performance improvement
  - Timeout optimization: 1 second → 0.5 seconds
  - Added `skip_encode_mobile = True` to optimize read performance
  - Follow manual Page 5 process, reduce read count

## Version 7.0.0 (2025-12-22) - Main Program and Frontend
- **Major Update**: Removed circular buffer, switched to downsampling queue architecture
  - Removed fixed-size circular buffer (`realtime_data_buffer`, `realtime_time_buffer`)
  - Switched to `web_data_queue` to store downsampled data for frontend use
  - Downsampling ratio: 50 (take 1 point every 50 points, approximately 156 Hz update rate) -> Currently 25:1
  - Frontend data transmission reduced approximately 98% (50:1 downsampling) -> Currently 25:1
  - CSV and SQL still use raw data (no downsampling, maintain complete data)
- **Improvement**: Frontend display optimization
  - Incremental update method: Use `push()` to add new data to chart right side
  - Use `splice()` to remove left side old data, maintain fixed window size (500 points) -> Currently 1000
  - Update frequency: 200ms → 100ms
  - Disabled animation: `animation: false` (reduces flicker and improves real-time performance)
  - Disabled interaction hints: `interaction.mode: 'none'` (reduces CPU consumption)
  - No data points displayed: `pointRadius: 0` (improves plotting performance)
- **Improvement**: Stop logic optimization
  - Immediately update UI (solves delay issue)
  - Stop frontend update first, then send stop request to backend
  - Even if network error, UI immediately stops
- **Improvement**: Status synchronization
  - Check backend `is_collecting` status
  - If backend stopped and no new data, automatically sync frontend UI
  - Check backend status on page load, automatically restore UI

## Version 6.0.2 (2025-12-22)
- **Major Update**: Fixed-size circular buffer architecture
  - Use numpy array to create fixed-size circular buffer (234,360 data points)
  - Data starts writing from 10th second position, first 9 seconds remain 0
  - When data exceeds 10 seconds, automatically push old data forward (10th second → 1st second → 2nd second... → 9th second → 10th second)
  - Time array synchronously updated, first 9 elements are 0, only last element has time value
  - Ensures data continuously moves forward, won't stay at same position
- **Improvement**: Stop logic optimization
  - Immediately stop DAQ reading, then stop data collection thread
  - Remaining file upload and save execute in background, don't block frontend response
  - Added timeout mechanism, avoid infinite waiting
- **Cleanup**: Removed unused variables and outdated comments
  - Removed `realtime_time_write_index`, `sql_data_buffer`, `sql_buffer_max_size` and other unused variables
  - Cleaned outdated and unnecessary comments
  - Updated all program file version numbers to 6.0.2

## Version 6.0.1
- **Fixed**: Fixed frontend data point count instability issue
  - Fixed backend buffer truncation logic: Ensure truncation retains complete samples (must be multiple of 3)
  - Fixed frontend data processing logic: Ensure only complete samples processed, avoid incomplete samples causing data point count inconsistency
  - Fixed frontend data point limit calculation: Changed to limit sample count instead of data point count (78,120 samples = 234,360 data points)
  - Simplified frontend grouping logic, ensure three channels always have consistent data point count

## Version 6.0.0
- **Major Update**: Thread architecture refactoring
  - Separated CSV and SQL writing into independent threads
  - Created 5 independent threads: Flask Thread, DAQ Reading Thread, Collection Thread, CSV Writer Thread, SQL Writer Thread
  - Use `queue.Queue` for inter-thread communication, ensure thread safety
  - Each component runs in independent thread, won't block each other
  - Data flow: DAQ → Collection Thread → CSV/SQL Queue → Respective write threads
- **Improvement**: Frontend display optimization
  - Display last 10 seconds of data (78,120 data points/channel)
  - No sampling, plot all data points to maintain waveform integrity
  - Update frequency: Every 200ms
  - Data point count display updates in real-time
- **Improvement**: Backend buffer optimization
  - Buffer size: 10 seconds of data volume (234,360 data points)
  - Retain last 10 seconds of data for frontend display
- **Added**: Thread synchronization mechanism
  - Use `queue.Queue` for inter-thread communication (thread-safe)
  - Wait for all queues to finish processing on stop, ensure no data loss

## Version 5.0.0
- **Major Update**: Removed Master.ini, switched to csv.ini and sql.ini
  - Split Master.ini functionality into two independent configuration files
  - csv.ini: Contains CSV file splitting interval settings ([DumpUnit] section `second` parameter)
  - sql.ini: Contains SQL upload interval settings ([DumpUnit] section `second` parameter)
  - Unified naming rules: Both configuration files use `second` as parameter name
  - Frontend settings page update: Removed Master.ini section, added csv.ini section
  - All functionality remains unchanged, only configuration file structure changed
- **Improvement**: Unified form field naming rules
  - CSV file splitting interval field: `csv_second`
  - SQL upload interval field: `sql_second`
  - Maintain naming rule consistency
- **Added**: Website favicon support
  - All pages (index.html, config.html, files.html) use imCloud.jpg as favicon
  - Use Flask's `url_for('static', filename='imCloud.jpg')` to correctly load

## Version 4.2.0
- **Improvement**: Frontend display time scale set to 10 seconds
  - Frontend chart displays last 10 seconds of data (approximately 78,120 data points per channel)
  - Backend buffer limited to 10 seconds of data volume (234,360 data points, includes 3 channels)
  - Calculation: 7812 Hz × 10 seconds = 78,120 points/channel
  - Optimize memory usage, avoid buffer infinite growth

## Version 4.1.0
- **Major Update**: SQL upload logic refactoring
  - Changed to temporary file mechanism: Data first written to temporary CSV file, scheduled upload
  - Create temporary file directory (`.sql_temp`), file naming format: `{timestamp}_sql_temp.csv`
  - Added scheduled upload thread (`sql_upload_timer_loop`), checks and uploads every `sql_upload_interval` seconds
  - After successful upload, automatically delete temporary file and immediately create new temporary file (avoid data overflow)
  - On stop, check and upload all remaining temporary files
  - Reduce memory usage: Data directly written to file, doesn't occupy memory buffer
  - Data persistence: Even if program abnormally terminates, temporary files remain
- **Added**: `sql_uploader.py` added `upload_from_csv_file()` method
  - Read data from CSV file and batch upload to SQL server
  - Supports automatic table creation (if doesn't exist)
  - Includes error handling and retry mechanism

## Version 4.0.0
- **Improvement**: Code comments completion
  - Added complete Chinese comments for all core modules
  - All functions and classes have detailed docstrings
  - Explain function purpose, parameters, return values, notes
  - Removed all redundant comments and step markers
  - Improved code readability and maintainability
- **Improvement**: Technical documentation update
  - Updated README.md and 程式運作說明.md to match current code
  - Ensure documentation matches actual code functionality

## Version 3.0.0
- **Major Update**: Refactored data read logic
  - Implemented Normal Mode and Bulk Mode automatic switching mechanism
  - Dynamically select read mode based on buffer status (buffer_count)
  - Normal Mode: When buffer_count ≤ 123, read from Address 0x02
  - Bulk Mode: When buffer_count > 123, read from Address 0x15 (maximum 9 samples)
  - FIFO buffer size(0x02) read together with data, ensure data consistency
- **Improvement**: Read efficiency optimization
  - Read Header and data in one read, reduce Modbus communication count
  - Use `_read_registers_with_header()` method to uniformly handle read logic
  - Reference LabView conversion version (G.py) implementation method
- **Improvement**: Code cleanup
  - Removed all redundant comments and step markers
  - Simplified code structure, improved readability
  - Removed no longer used old methods (`_read_fifo_length`, `_read_raw_block`, etc.)
- **Improvement**: Real-time data display
  - Removed data point count limit (originally limited to 100000 data points)
  - Now retains and displays all data
- **Improvement**: Documentation update
  - Updated README.md and 程式運作說明.md
  - Detailed explanation of Normal Mode and Bulk Mode operation
  - Updated data flow diagrams and architecture descriptions

## Version 2.3.0
- **Added**: Support for specifying port on startup
  - Can specify Flask server port via command line parameter `--port` or `-p`
  - Startup scripts `run.sh` and `run_with_logs.sh` support passing port parameter
  - Default port still 8080, backward compatible
  - Automatic port range validation (1-65535)

## Version 2.2.0
- **Refactoring**: `prowavedaq.py` architecture optimization
  - Reorganized code structure, clearly distinguish public API and internal methods
  - Simplified read logic, removed `remaining_data` mechanism (each read is complete batch)
  - Improved Modbus connection management (`_connect`, `_disconnect`, `_ensure_connected`)
  - Added Modbus register constant definitions (`REG_SAMPLE_RATE`, `REG_FIFO_LEN`, etc.)
  - Modular read flow (`_read_fifo_length`, `_read_raw_block`, `_convert_raw_to_float_samples`)
  - Improved error handling and reconnection logic
  - Ensure each read only processes complete XYZ three-axis groups, avoid channel misalignment
- **Improvement**: Code comments
  - Added detailed Chinese comments for all core modules
  - Explain function purpose, parameters, return values, notes
  - Explain key design decisions and data flow
  - Improved code readability and maintainability
- **Improvement**: Logging system
  - Unified Debug message labels to `[DEBUG]` (consistent with other levels)
  - Improved log output format consistency

## Version 2.1.0
- **Added**: Unified logging system (`logger.py`)
  - Provides unified log format: `[YYYY-MM-DD HH:MM:SS] [LEVEL] Message`
  - Supports four levels: INFO, Debug, Error, Warning
  - Automatic timestamp
  - Can control Debug message on/off
- **Fixed**: Channel misalignment issue
  - Handle cases where data length is not multiple of 3
  - Use `remaining_data` mechanism to track remaining data points
  - Ensure only complete samples processed each time (X, Y, Z combination)
  - Multi-thread safe protection (using lock mechanism)
- **Fixed**: Timestamp calculation
  - Automatically calculate timestamp for each sample based on sample rate
  - Ensure timestamp continuity when splitting files
  - Time interval per sample = 1 / sample_rate seconds
- **Improvement**: Data read logic
  - Added data integrity checks
  - Automatically clear remaining data on reconnection
  - Process remaining data on stop reading
- **Improvement**: File splitting logic
  - Ensure split position at sample boundary (multiple of 3)
  - SQL upload also ensures sample boundary
- **Improvement**: Log output
  - Hide Flask HTTP request logs
  - Only display application log messages
- **Added**: Channel labels
  - CSV headers clearly label channel correspondence: Channel_1(X), Channel_2(Y), Channel_3(Z)
- **Added**: Analysis document
  - `通道錯誤可能性分析.md` - Detailed analysis of situations that may cause channel errors

## Version 2.0.0
- **Added**: SQL database upload functionality
  - Supports MySQL/MariaDB
  - Optional SQL upload functionality
  - Independent `sql.ini` configuration file
  - Frontend can choose to use INI settings or manual input
- **Added**: Data protection mechanism
  - Retain data in buffer when SQL upload fails
  - Maximum 3 retries, incremental delay
  - Only remove from buffer after successful upload
- **Added**: Memory protection mechanism
  - SQL buffer upper limit setting (maximum 10,000,000 data points)
  - Force upload when exceeding limit
- **Improvement**: Configuration file management interface
  - Changed to fixed input field mode, prevent accidental parameter deletion
  - Supports three configuration files: `ProWaveDAQ.ini`, `Master.ini`, `sql.ini`
- **Improvement**: Master.ini added `sql_upload_interval` parameter
  - Controls SQL upload interval (seconds)
  - Works same as CSV `second` parameter

## Version 1.0.2
- Fixed: When reading, entering config page then returning to main page, status automatically restores
- Added: File browser functionality, can browse folders and files in output directory
- Added: File download functionality

## Version 1.0.1
- Changed HTML parts to templates to simplify Python code cleanliness

## Version 1.0.0
- Initial version release
- Implemented basic real-time data acquisition and visualization functionality
- Web interface control
- Automatic CSV file splitting storage

---

> **Multi-language Version / 多語言版本**  
> [中文版本 (CHANGELOG.md)](CHANGELOG.md) | [English Version (CHANGELOG_EN.md)](CHANGELOG_EN.md)