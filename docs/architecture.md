# Architecture

## Threads

| Thread | Task |
|---|---|
| Main | Starts the web server and waits |
| Flask | Pages and HTTP API |
| Reading | Empties the sensor FIFO into the read queue |
| Collection | Copies each block to the web, CSV and SQL queues |
| CSV writer | Writes and splits CSV files; only if CSV is on |
| SQL writer | Writes temporary files and uploads them; only if SQL is on |

## Reading the sensor

| Register | Function | Meaning |
|---|---|---|
| `0x01` | write | Sample rate |
| `0x02` | FC04 read | First word: number of values waiting in the FIFO. The values follow |

One read returns the FIFO size and up to 123 values, which is 41 samples of three axes. The size in one
answer decides how much the next read asks for, so no separate size request is needed while data is
waiting. A signed 16-bit value divided by 8192 gives g.

When an acquisition starts, the FIFO is emptied first (up to 500 reads), so samples from before the start
are not stored.

## Queues

| Queue | Capacity | When full |
|---|---|---|
| Read | 50,000 blocks | Drops the oldest block |
| Web | 50,000 blocks | Drops the 10 oldest blocks |
| CSV | 50,000 blocks | Discards the new block, logs a warning |
| SQL | 50,000 blocks | Discards the new block, logs a warning |

## Chart data

Within each block, one sample of every 25 is sent to the browser. A full block of 41 samples gives two
points, so the real ratio is a little lower than 25 to 1. No filter is applied before this step.

## Stopping

`/stop` ends the reading and answers at once. A background thread then waits up to 5 seconds for each
writer, uploads the remaining temporary files and closes everything.
