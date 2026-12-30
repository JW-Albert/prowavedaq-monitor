# Deployment

The quick start in the [README](../README.md) is enough for most uses. The scripts below change more
than this project, so read this page before running them.

## deploy.sh

For Debian and Ubuntu. The script:

- runs `apt update` and **`apt upgrade -y`**, which upgrades all packages on the machine
- installs `python3`, `pip` and `venv`
- **deletes an existing `venv/`** and creates a new one
- installs `src/requirements.txt`
- adds the user to the `dialout` group when run with `sudo`, otherwise prints the command

Log out and in again after joining `dialout`. The warning about a missing `API/Master.ini` can be
ignored; that file is no longer used.

## run.sh

`./run.sh [port]` always starts an OpenVPN connection through `connection.sh` first, then sets the USB
serial latency timer to 1 ms (`sudo`), starts the program, and disconnects at the end.

- It needs an `.ovpn` file in `API/` and `API/connection_config.txt`, created with
  `./connection.sh --setup`. Neither is in the repository.
- `connection.sh` may install OpenVPN with `apt`, including a system upgrade.
- **Disconnecting stops every OpenVPN process on the machine**, not only this one.

Without a VPN, start the program directly and set the latency timer yourself if you need it:

```bash
source venv/bin/activate
echo 1 | sudo tee /sys/bus/usb-serial/devices/ttyUSB0/latency_timer
python src/main.py --port 8080
```

## Network and logs

The server listens on all interfaces, on port 8080 by default. It has no login, so run it only on a
trusted network. Logs go to the terminal and to `logs/loguru.log`, which rotates at 10 MB and is kept
for 7 days.

## Troubleshooting

| Symptom | Check |
|---|---|
| `Modbus connect failed` | Is the port correct (`ls /dev/ttyUSB*`)? Are you in the `dialout` group (`groups`)? Does another program use the port? |
| No data after starting | Stop the program, then run `python docs/diagnostic.py`. It reads the sensor directly. Port and baud rate are constants at the top of the script |
| The chart stays empty | Can the browser load Chart.js from the internet? Is another chart page open? |
| No CSV file | Is the CSV option selected? Is `output/` writable, and is there disk space? |
| SQL upload fails | Check `API/sql.ini` and whether the server accepts remote connections. Data that was not uploaded is in `.sql_temp/` |
