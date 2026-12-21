# Chargery BMS 16S D-Bus Driver for Victron Venus OS

**[English](#english) | [Русский](#русский)**

---

## English

A lightweight, native Python 3 D-Bus driver for **Chargery BMS (16S configuration, e.g., BMS16T / BMS24T)** designed for Victron Energy GX devices (**CCGX, Cerbo GX**, etc.) running **Venus OS v3.x+**.

Unlike legacy solutions, this driver **does not modify any system QML/GUI files**, survives Venus OS firmware updates cleanly via `/data/rc.local`, and prevents flash (eMMC) wear by keeping history statistics and logs strictly in RAM (`tmpfs`).

### Key Features

* **Zero GUI Modifications:** Uses standard `com.victronenergy.battery` D-Bus paths — works out of the box with the stock Victron UI and VRM Portal.
* **Protocol Support:** Designed for **Chargery Protocol V1.21–V1.25** (15-byte `0x57` system packet) and **forward-compatible with V1.26+**.
* **Dynamic DVCC Control:**
  * Automatically reads target **CVL (`MaxChargeVoltage`)** from the BMS *End voltage of cell* setting.
  * **Taper Charge:** Smoothly reduces `MaxChargeCurrent` when the highest cell reaches `3.42 V` to allow passive balancing without triggering overvoltage cutoffs.
  * Automatic charge/discharge blocking on cell overvoltage, undervoltage, or low temperature.
* **Full Victron UI & VRM Integration:** Displays individual cell voltages (`Cell 1..16`), Min/Max cell IDs, cell delta, `TimeToGo`, alarms (including `CellImbalance`), and `History` stats.

### Screenshots

> *Upload your CCGX / VRM screenshots into an `images/` folder in this repository to display them below.*

| Main | Battery Details (Cells) | DVCC Parameters |
| :---: | :---: | :---: |
| ![Main Screen](images/main.png) | ![Details Screen](images/details.png) | ![Parameters Screen](images/parameters.png) |

### Hardware Preparation & Wiring

Chargery BMS outputs UART telemetry at **115200 baud (8N1)** with **inverted logic** through the 4-pin **COM3 (Data)** port on the main unit (next to the display connector).

#### Pinout (BMS COM3 -> USB-TTL Adapter)
* **GND** -> **GND**
* **TX** -> **RX**
* **RX** -> *Do not connect*
* **VCC (+5V)** -> **Do not connect!** *(Never connect VCC between the BMS and USB adapter to avoid ground loops).*

#### Option 1: Software Inversion on Genuine FTDI Chips (Recommended)
Genuine **FT232RL / FT231X** chips can invert UART signals directly in EEPROM (fake FTDI, CH340, and CP2102 chips do not support this):
1. Connect the FTDI adapter to a Windows PC and launch the official **FT_PROG** utility.
2. Click *Devices -> Scan and Parse*, then navigate to *USB EEPROM -> Hardware Specific -> Invert RS232 Signals*.
3. Check **Invert RXD** and **Invert TXD**, then click *Devices -> Program*.
4. Unplug and replug the adapter — the inversion is permanently stored in the chip.

#### Option 2: Hardware Inverter for Any USB-TTL Adapter (CH340, CP2102, etc.)
If you do not have a genuine FTDI adapter, invert the TTL signal using a single NPN transistor (`BC547`, `2N2222`, or `2N3904`) and two resistors:

```text
Chargery BMS (COM3)                       USB-TTL Adapter (CH340/CP2102)

  TX  ──[ 1 kΩ ]──┬── Base (BC547)        +3.3V / +5V ──[ 4.7 kΩ ]──┬── RX
                  │                                                 │
                 GND ◄── Emitter ◄──────── Collector ───────────────┘
                  │
  GND ────────────┴──────────────────────────────────────────────────── GND
```
![TTL Inverter Schematic](images/inverter.svg)

### Installation, Update & Removal

#### Important Prerequisite Before First Install
> **CRITICAL:** During the initial installation, **ONLY the Chargery BMS USB-to-TTL adapter must be connected** to the USB ports of your GX device!
> Temporarily disconnect all other USB-serial devices (VE.Direct cables, GPS dongles, MK3-USB, etc.). The installer automatically detects the single connected `/dev/ttyUSB*` adapter, reads its FTDI serial number (`ID_SERIAL_SHORT`), and creates a dedicated `udev` rule (`10-chargery-bms.rules`) so that:
> 1. The adapter is permanently mapped to `/dev/ttyChargery` regardless of reboot order.
> 2. Victron's `serial-starter` service ignores this port (`VE_IGNORE="1"`) and never hijacks it.

#### One-Line Installer / Manager
Connect to your GX device via SSH as `root` and run:

```bash
wget -O /tmp/install.sh https://githubusercontent.com/Jabber-se/venus-dbus-chargerybms/main/install.sh && bash /tmp/install.sh
```

* **Fresh install:** Guides you through detecting the USB adapter, configuring `udev`, setting up the `daemontools` service, and adding an auto-restore hook to `/data/rc.local` (creating a backup at `/data/rc.local.bak`).
* **Already installed:** Compares your local `VERSION` against GitHub and offers an interactive menu to **Update** or **Completely Uninstall** the driver (cleanly restoring `/data/rc.local`).

### Configuration & Service Management

Edit battery capacity, current limits, and thresholds at the top of `/data/etc/dbus-chargery/dbus-chargery.py`, then restart the service:

```bash
svstat /service/dbus-chargery   # Check status
svc -t /service/dbus-chargery   # Restart service
svc -d /service/dbus-chargery   # Stop service
svc -u /service/dbus-chargery   # Start service
```

### Diagnostic & Calibration Utility (`cells.py`)

Note that `cells.py` is **not part of the core D-Bus driver**, but a standalone CLI diagnostic tool. It is intended for testing and troubleshooting when the Chargery BMS exhibits inaccurate cell voltage measurements (e.g., static voltage offsets or balancing drift).

* Temporarily pauses the background `dbus-chargery` service to read raw UART packets directly (and automatically resumes the service on `Ctrl+C`).
* Displays a live static terminal dashboard of all 16 cell voltages, pack total, calculated average cell voltage (`Total / 16`), and the exact mV calibration offset required for each cell.

```bash
/data/etc/dbus-chargery/cells.py
```

---

## Русский

Лёгкий нативный D-Bus драйвер на Python 3 для **Chargery BMS (сборка 16S, модели BMS16T / BMS24T)** под устройства Victron Energy GX (**CCGX, Cerbo GX** и др.) на базе **Venus OS v3.x+**.

В отличие от старых решений, драйвер **не изменяет системные QML-файлы интерфейса**, корректно переживает обновления прошивки Venus OS через `/data/rc.local` и не изнашивает встроенную флеш-память (eMMC) — история и логи работают исключительно в оперативной памяти (RAM).

### Основные возможности

* **Без правки интерфейса:** Использует стандартные пути D-Bus `com.victronenergy.battery` — работает напрямую со штатным экраном CCGX и порталом VRM.
* **Поддержка протоколов:** Разработан под **Chargery Protocol V1.21–V1.25** (15-байтный системный пакет `0x57`) и **полностью совместим с V1.26+**.
* **Динамическое управление DVCC:**
  * Автоматически считывает целевое напряжение заряда **CVL (`MaxChargeVoltage`)** из настройки *End voltage of cell* самой BMS.
  * **Taper Charge (плавное снижение тока):** При достижении верхней ячейкой порога `3.42 В` снижает ток заряда (`MaxChargeCurrent`), давая пассивному балансиру время выровнять сборку без улёта в отсечку.
  * Автоматическая блокировка заряда/разряда при перезаряде, переразряде или низкой температуре.
* **Полная интеграция в меню CCGX и VRM:** Поячеечные напряжения (`Cell 1..16`), ID мин/макс ячеек, дельта разбаланса, `TimeToGo`, аварии (включая `CellImbalance`) и статистика в разделе `History`.

### Аппаратная подготовка и схема подключения

Chargery BMS передаёт телеметрию по UART на скорости **115200 бод (8N1)** с **инвертированной логикой** через 4-пиновый разъём **COM3 (Data)** на основном блоке BMS (рядом с разъёмом экрана).

#### Распиновка разъёма (BMS COM3 -> USB-TTL адаптер)
* **GND** -> **GND**
* **TX** -> **RX**
* **RX** -> *Не подключать*
* **VCC (+5V)** -> **Не подключать!** *(Никогда не соединяйте пин питания между BMS и USB-адаптером во избежание уравнивающих токов по земле).*

#### Вариант 1: Программная инверсия в чипе FTDI (рекомендуемый)
Оригинальные чипы **FT232RL / FT231X** позволяют включить инверсию сигналов прямо в EEPROM (поддельные FTDI, а также CH340 и CP2102 эту функцию не поддерживают):
1. Подключите адаптер FTDI к ПК с Windows и запустите официальную утилиту **FT_PROG**.
2. Нажмите *Devices -> Scan and Parse* и откройте ветку *USB EEPROM -> Hardware Specific -> Invert RS232 Signals*.
3. Установите галочки **Invert RXD** и **Invert TXD**, затем нажмите *Devices -> Program*.
4. Переподключите адаптер — инверсия сохраняется в памяти чипа навсегда.

#### Вариант 2: Аппаратный инвертор для любых адаптеров (CH340, CP2102 и др.)
Если под рукой нет оригинального FTDI, логику TTL легко инвертировать на одном любом маломощном NPN-транзисторе (`BC547`, `2N2222`, `2N3904`) и двух резисторах:

```text
Chargery BMS (COM3)                       USB-TTL Adapter (CH340/CP2102)

  TX  ──[ 1 kΩ ]──┬── Base (BC547)        +3.3V / +5V ──[ 4.7 kΩ ]──┬── RX
                  │                                                 │
                 GND ◄── Emitter ◄──────── Collector ───────────────┘
                  │
  GND ────────────┴──────────────────────────────────────────────────── GND
```

### Установка, обновление и удаление

#### Важное условие перед первичной установкой
> **ВНИМАНИЕ:** На момент первой установки к USB-портам вашего GX-устройства должен быть подключён **ТОЛЬКО адаптер Chargery BMS**!
> Временно отключите все остальные USB-UART устройства (кабели VE.Direct, GPS-приёмники, MK3-USB и т.д.). Установщик сам найдёт единственный подключённый `/dev/ttyUSB*`, считает серийный номер чипа FTDI (`ID_SERIAL_SHORT`) и создаст правило `udev` (`10-chargery-bms.rules`), которое:
> 1. Намертво привязывает адаптер к постоянному имени `/dev/ttyChargery` независимо от порядка перезагрузки.
> 2. Запрещает системной службе `serial-starter` перехватывать этот порт (`VE_IGNORE="1"`).

#### Запуск установщика / менеджера одной командой
Подключитесь к GX-устройству по SSH под пользователем `root` и выполните:

```bash
wget -O /tmp/install.sh https://githubusercontent.com/Jabber-se/venus-dbus-chargerybms/main/install.sh && bash /tmp/install.sh
```

* **Новая установка:** Скрипт определит USB-адаптер, создаст правило `udev`, настроит фоновую службу `daemontools` и добавит блок автовосстановления в `/data/rc.local` (предварительно сохранив резервную копию `/data/rc.local.bak`).
* **Если драйвер уже установлен:** Скрипт сверит локальную переменную `VERSION` с версией на GitHub и предложит меню: **Обновить** или **Полностью удалить** драйвер (с очисткой `/data/rc.local`).

### Настройка и управление службой

Ёмкость батареи, токи заряда/разряда и пороги защиты задаются в шапке файла `/data/etc/dbus-chargery/dbus-chargery.py`. После изменения параметров перезапустите службу:

```bash
svstat /service/dbus-chargery   # Проверить статус службы
svc -t /service/dbus-chargery   # Перезапустить службу
svc -d /service/dbus-chargery   # Остановить службу
svc -u /service/dbus-chargery   # Запустить службу
```

### Утилита диагностики и калибровки (`cells.py`)

Скрипт `cells.py` **не является частью основного драйвера** — это вспомогательная консольная утилита для тестирования и диагностики в ситуациях, когда у Chargery BMS возникают проблемы с корректным измерением напряжений ячеек (статические смещения каналов или разбег при балансировке).

* На время работы автоматически ставит на паузу фоновую службу `dbus-chargery`, чтобы напрямую читать пакеты из UART, а при выходе (`Ctrl+C`) сам запускает её обратно.
* Выводит в терминал статичную обновляемую таблицу всех 16 ячеек, общее напряжение сборки, расчётное среднее на банку (`Total / 16`) и точную поправку в милливольтах для калибровки каждой ячейки.

```bash
/data/etc/dbus-chargery/cells.py
```

---

## License

MIT License — see [LICENSE](LICENSE).
