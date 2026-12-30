# HTTP API

All answers are JSON unless stated otherwise. `success` is `false` when a request fails; `message` then
usually gives the reason. There is no login.

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Chart page (HTML) |
| GET | `/files_page` | File browser (HTML) |
| GET, POST | `/config` | Settings page (HTML); POST saves the form |
| GET | `/data` | New chart data |
| GET | `/status` | Whether an acquisition is running |
| POST | `/start` | Start an acquisition |
| POST | `/stop` | Stop it |
| GET | `/files?path=` | List a folder below `output/ProWaveDAQ/` |
| GET | `/download?path=` | Download a file from there |

## GET /data

```json
{
  "success": true,
  "data": [0.01, -0.02, 0.98],
  "counter": 123,
  "sample_rate": 7812,
  "is_collecting": true,
  "start_time": "2026-01-06T10:00:00.000000"
}
```

`data` holds X, Y, Z, X, Y, Z and so on, reduced to 1 of 25 samples. **Reading removes the data from the
queue**, so a second client gets only what the first one left. `start_time` is present only while an
acquisition runs. The chart page asks every 100 ms and keeps 1,000 points.

## GET /status

```json
{"success": true, "is_collecting": false, "counter": 0}
```

## POST /start

```bash
curl -X POST http://localhost:8080/start \
  -H 'Content-Type: application/json' \
  -d '{"label": "test_001", "csv_enabled": true, "sql_enabled": false}'
```

| Field | Default | Meaning |
|---|---|---|
| `label` | required | Used in folder and file names |
| `csv_enabled` | `true` | Write CSV files |
| `sql_enabled` | from `API/sql.ini` | Upload to the database |
| `sql_host`, `sql_port`, `sql_user`, `sql_password`, `sql_database` | from `API/sql.ini` | Override the connection |

Success returns `Data collection started (Rate: 7812Hz)`. Without a sensor the answer is
`{"success": false, "message": "Start failed: Modbus connect failed"}`.

## POST /stop

Returns at once. The remaining data is written and uploaded in the background.

## GET /files

Returns `items`, each with `name`, `type` (`file` or `directory`), `path` and, for files, `size` in
bytes, and `current_path`.
