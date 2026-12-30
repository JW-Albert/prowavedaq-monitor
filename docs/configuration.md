# Configuration

Settings are INI files in `API/`. Edit them directly or on the `/config` page. Changes apply at the
next start of an acquisition. Do not put comments behind a value: the parser would read them as part of
the value.

## API/ProWaveDAQ.ini

| Section | Key | Default | Meaning |
|---|---|---|---|
| `[ProWaveDAQ]` | `serialport` | `/dev/ttyUSB0` | Serial port of the sensor |
| | `baudrate` | `3000000` | |
| | `samplerate` | `7812` | Hz per axis, written to the sensor |
| | `slaveid` | `1` | Has no effect with the pinned pymodbus version: requests always go to ID 1 |

## API/csv.ini

| Section | Key | In the repository | Meaning |
|---|---|---|---|
| `[CSVServer]` | `enabled` | `false` | Not used when an acquisition starts; the start request decides, and CSV is on by default |
| `[DumpUnit]` | `second` | `60` | Length of one CSV file in seconds |

## API/sql.ini

| Section | Key | In the repository | Meaning |
|---|---|---|---|
| `[SQLServer]` | `enabled` | `false` | Used when the start request does not say |
| | `host`, `port`, `user`, `password`, `database` | placeholders, port `3306`, database `daq-prowavedaq-data` | MySQL or MariaDB connection |
| `[DumpUnit]` | `second` | `60` | Upload interval in seconds; 0 or less uses the value from `csv.ini` |

Do not commit real credentials.

## CSV files

```text
output/ProWaveDAQ/<YYYYMMDDHHMMSS>_<label>/<YYYYMMDDHHMMSS>_<label>_001.csv
```

The columns are `Timestamp`, `Channel_1(X)`, `Channel_2(Y)` and `Channel_3(Z)`, in g. A new file starts
after sample rate x `second` rows, about 468,720 rows with the default settings. Data is flushed about
once per second and synced to disk when a file closes.

## SQL tables

There is one table per CSV file name. Characters that are not allowed are replaced, and a name that
starts with a digit gets the prefix `t_`. The columns are `id`, `timestamp` (`DATETIME(6)`), `label`,
`channel_1`, `channel_2` and `channel_3`.

Rows are first written to `.sql_temp/` in the output folder. An upload is tried up to three times. If it
still fails, the temporary file is kept.
