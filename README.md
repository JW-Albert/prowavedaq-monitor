# prowavedaq-monitor

Reads a ProWaveDAQ three-axis vibration sensor over Modbus RTU, shows the signal in the browser, and
stores it as CSV files or in MySQL/MariaDB.

[繁體中文](README.zh-TW.md)

## Why

The sensor keeps samples only in a small hardware FIFO. The host has to empty it continuously, or
samples are lost. Drawing a chart or waiting for a database in the same loop would slow the reading
down. This project reads the sensor in its own thread and hands the data to the chart, the CSV writer
and the SQL uploader through separate queues, so a slow database does not hold up the reading.

## Verification status

**Not verified on hardware in this repository.** There is no recorded test run with a sensor and no
automated tests. Without hardware, the web server and its pages have been checked to load; starting an
acquisition then fails with `Modbus connect failed`.

## Quick start

You need Linux, Python 3.10 or later, and the sensor on a USB serial adapter.

```bash
git clone https://github.com/JW-Albert/prowavedaq-monitor.git && cd prowavedaq-monitor
python3 -m venv venv && source venv/bin/activate
pip install -r src/requirements.txt
sudo usermod -aG dialout "$USER"        # serial port access; log out and in again afterwards
python src/main.py --port 8080
```

Open `http://localhost:8080/`, enter a label, and start. The chart shows the live signal and CSV files
appear in `output/ProWaveDAQ/<time>_<label>/`. If the sensor is not at `/dev/ttyUSB0`, change
`serialport` in `API/ProWaveDAQ.ini`.

Without a sensor you can still open the pages, edit the settings and browse stored files.

## Hardware

| Item | Value |
|---|---|
| Sensor | ProWaveDAQ PW-RVT-2-4, three axes |
| Connection | RS-485 to USB, `/dev/ttyUSB0` |
| Protocol | Modbus RTU, 3,000,000 baud, 8N1, slave ID 1 |
| Sample rate | 7,812 Hz per axis by default |
| Output unit | g (raw 16-bit value / 8192) |

The vendor's protocol description is in
[docs/RS485_ModbusRTU通訊說明_PwDAQ.pdf](docs/RS485_ModbusRTU通訊說明_PwDAQ.pdf) (Chinese).

## Architecture

```mermaid
flowchart LR
    S["Sensor FIFO"] -->|Modbus RTU| R["Reading thread"]
    R --> C["Collection thread"]
    C -->|1 of 25 samples| W["Web queue"] --> B["Browser chart"]
    C --> Q1["CSV queue"] --> F["CSV files"]
    C --> Q2["SQL queue"] --> T["Temporary file"] --> D["MySQL / MariaDB"]
```

One process runs the Flask server and all threads. The data for storage is not reduced; only the chart
gets fewer points. See [docs/architecture.md](docs/architecture.md).

| Path | Contents |
|---|---|
| `src/main.py` | Web server, queues, file splitting |
| `src/prowavedaq.py` | Modbus communication with the sensor |
| `src/csv_writer.py`, `src/sql_uploader.py` | Storage |
| `API/` | Settings (INI) |
| `docs/` | Documentation and a sensor diagnostic script |

## Design decisions

- **One queue per consumer.** A slow database does not delay the CSV files or the chart. The cost is
  memory, and data is discarded once a queue is full.
- **Upload SQL data from a temporary file.** Rows are collected on disk and uploaded in batches, so a
  failed upload keeps its file. The cost is a delay of one upload interval before data is in the
  database.
- **Timestamps from counting samples.** Every row gets start time + sample number / sample rate, which
  removes scheduling jitter. The cost: if samples are lost, all later timestamps are too early.
- **Send the chart 1 of 25 samples.** This keeps the browser responsive. The cost is that the chart
  shows aliasing, because no filter is applied; use the CSV files for analysis.

## Limitations

- Samples are lost when a queue is full (50,000 blocks each). The CSV and SQL queues discard the newest
  block and log a warning.
- If a block ends exactly at the end of a file, it is written to that file and again to the next one.
- Read errors are counted and logged, but the program does not reconnect. If the sensor is unplugged,
  stop and start the acquisition.
- Only slave ID 1 works. The `slaveid` setting is read but has no effect.
- After stopping, each writer gets at most 5 seconds to empty its queue. The rest is lost.
- SQL rows go to a table named after the CSV file that is current at upload time, so rows from the end
  of one file can be in the table of the next.
- Each sample block goes to only one browser. Two open chart pages each show part of the signal.
- The chart loads Chart.js from a CDN, so the browser needs internet access.
- There is no login. Run it only on a trusted network.

## Documentation

- [Configuration](docs/configuration.md): INI files, output files and tables
- [Deployment](docs/deployment.md): install and start scripts, troubleshooting
- [HTTP API](docs/api.md)
- [Architecture](docs/architecture.md)
- [Changelog](CHANGELOG_EN.md)

## Related projects

This project replaces [ProWaveDAQ-Python-Package-Unit](https://github.com/JW-Albert/ProWaveDAQ-Python-Package-Unit)
and [ProWaveDAQ-C-Package-Unit](https://github.com/JW-Albert/ProWaveDAQ-C-Package-Unit).
[pet7h24m-monitor](https://github.com/JW-Albert/pet7h24m-monitor) is the same design for the
ICP DAS PET-7H24M.

## License

[MIT](LICENSE). The vendor PDF, `docs/LabView.py` and the image in `src/static/` are third-party
material and are not covered by this license.
