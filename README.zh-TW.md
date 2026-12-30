# prowavedaq-monitor

以 Modbus RTU 讀取 ProWaveDAQ 三軸振動感測器，在瀏覽器顯示即時訊號，並存成 CSV 檔或寫入 MySQL/MariaDB。

[English](README.md)

## 為什麼做

感測器只把樣本放在容量不大的硬體 FIFO 裡，主機必須持續取走，否則樣本就會遺失。如果在同一個迴圈裡畫圖或等待資料庫，
讀取就會變慢。本專案用獨立的執行緒讀取感測器，再透過各自的佇列把資料交給圖表、CSV 寫入和 SQL 上傳，
資料庫變慢時不會拖住讀取。

## 驗證狀態

**本 repo 沒有實機驗證紀錄。** 沒有搭配感測器的測試紀錄，也沒有自動化測試。在沒有硬體的情況下，已確認網頁伺服器與各頁面可以載入；
此時開始採集會失敗，並顯示 `Modbus connect failed`。

## 快速開始

需要 Linux、Python 3.10 以上，以及接在 USB 序列轉接器上的感測器。

```bash
git clone https://github.com/JW-Albert/prowavedaq-monitor.git && cd prowavedaq-monitor
python3 -m venv venv && source venv/bin/activate
pip install -r src/requirements.txt
sudo usermod -aG dialout "$USER"        # 序列埠權限，執行後需重新登入
python src/main.py --port 8080
```

開啟 `http://localhost:8080/`，輸入標籤後開始採集。圖表會顯示即時訊號，CSV 檔會出現在
`output/ProWaveDAQ/<時間>_<標籤>/`。如果感測器不在 `/dev/ttyUSB0`，請修改 `API/ProWaveDAQ.ini` 的
`serialport`。

沒有感測器時，仍可開啟頁面、修改設定，以及瀏覽已存的檔案。

## 硬體

| 項目 | 數值 |
|---|---|
| 感測器 | ProWaveDAQ PW-RVT-2-4，三軸 |
| 連接方式 | RS-485 轉 USB，`/dev/ttyUSB0` |
| 通訊協定 | Modbus RTU，3,000,000 baud，8N1，slave ID 1 |
| 取樣率 | 預設每軸 7,812 Hz |
| 輸出單位 | g（16 位元原始值 / 8192） |

廠商的通訊說明見
[docs/RS485_ModbusRTU通訊說明_PwDAQ.pdf](docs/RS485_ModbusRTU通訊說明_PwDAQ.pdf)。

## 系統架構

```mermaid
flowchart LR
    S["感測器 FIFO"] -->|Modbus RTU| R["讀取執行緒"]
    R --> C["收集執行緒"]
    C -->|每 25 個樣本取 1 個| W["網頁佇列"] --> B["瀏覽器圖表"]
    C --> Q1["CSV 佇列"] --> F["CSV 檔"]
    C --> Q2["SQL 佇列"] --> T["暫存檔"] --> D["MySQL / MariaDB"]
```

Flask 伺服器與所有執行緒都在同一個程序中。存檔的資料不會減少，只有圖表的點數較少。詳見
[docs/architecture.md](docs/architecture.md)。

| 路徑 | 內容 |
|---|---|
| `src/main.py` | 網頁伺服器、佇列與分檔 |
| `src/prowavedaq.py` | 與感測器的 Modbus 通訊 |
| `src/csv_writer.py`、`src/sql_uploader.py` | 儲存 |
| `API/` | 設定檔（INI） |
| `docs/` | 文件與感測器診斷程式 |

## 設計決策

- **每個用途各有一個佇列。** 資料庫變慢不會延誤 CSV 或圖表。代價是使用較多記憶體，而且佇列滿了會丟棄資料。
- **SQL 資料先寫入暫存檔再上傳。** 資料先存在磁碟，再分批上傳，上傳失敗時檔案仍會保留。代價是資料要等一個上傳間隔才會進資料庫。
- **時間戳由樣本數推算。** 每一列為開始時間 + 樣本序號 / 取樣率，可排除排程造成的抖動。代價是一旦有樣本遺失，之後的時間戳都會偏早。
- **圖表每 25 個樣本只取 1 個。** 這樣瀏覽器才不會變慢。代價是沒有先濾波，圖表會有混疊，分析時請使用 CSV 檔。

## 限制

- 佇列滿了會遺失樣本（每個佇列 50,000 個區塊）。CSV 與 SQL 佇列會丟棄最新的區塊，並記錄警告。
- 如果某個區塊剛好在檔案結尾結束，它會同時寫入該檔和下一個檔案。
- 讀取錯誤會計數並記錄，但程式不會重新連線。感測器被拔除後，請停止再重新開始採集。
- 只支援 slave ID 1。程式會讀取 `slaveid` 設定，但沒有作用。
- 停止後，每個寫入執行緒最多有 5 秒清空佇列，未寫完的資料會遺失。
- SQL 資料寫入的資料表，名稱取自上傳當下的 CSV 檔名，因此某個檔案末段的資料可能出現在下一個檔案的資料表中。
- 每個樣本區塊只會送給一個瀏覽器。同時開兩個圖表頁面時，各自只會看到部分訊號。
- 圖表從 CDN 載入 Chart.js，瀏覽器需要能連上網際網路。
- 沒有登入機制，請只在可信任的網路使用。

## 文件

以下文件除更新日誌外皆為英文。

- [設定](docs/configuration.md)：INI 檔、輸出檔案與資料表
- [部署](docs/deployment.md)：安裝與啟動腳本、疑難排解
- [HTTP API](docs/api.md)
- [架構](docs/architecture.md)
- [更新日誌](CHANGELOG.md)

## 相關專案

本專案取代 [ProWaveDAQ-Python-Package-Unit](https://github.com/JW-Albert/ProWaveDAQ-Python-Package-Unit)
與 [ProWaveDAQ-C-Package-Unit](https://github.com/JW-Albert/ProWaveDAQ-C-Package-Unit)。
[pet7h24m-monitor](https://github.com/JW-Albert/pet7h24m-monitor) 以相同設計支援泓格 PET-7H24M。

## 授權

[MIT](LICENSE)。廠商 PDF、`docs/LabView.py` 與 `src/static/` 中的圖片為第三方內容，不在此授權範圍內。
