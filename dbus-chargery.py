#!/usr/bin/env python3

"""
Created by admin@solarelectro.ru in 2021.
This code and its documentation can be found on: 
Used https://github.com/victronenergy/velib_python/blob/master/dbusdummyservice.py as basis for this service.
Reading information from Chargery BMS via Serial and publish the info on dbus.
Version 1.2.1, Chargery protocol version 1.25, Venus OS 3.55 support
"""
VERSION = "1.2.1"

import os
import sys
import json
import time
import signal
import struct
import logging
import serial
from gi.repository import GLib
from dbus.mainloop.glib import DBusGMainLoop

# Attach D-Bus to the GLib main loop before creating VeDbusService
DBusGMainLoop(set_as_default=True)

# Include standard Victron velib_python library (path for Venus OS v3.x)
sys.path.insert(1, '/opt/victronenergy/dbus-systemcalc-py/ext/velib_python')
from vedbus import VeDbusService

# ================= BATTERY CONFIGURATION =================
SERIAL_PORT = '/dev/ttyChargery'
BAUD_RATE = 115200
HISTORY_FILE = '/tmp/chargery_history.json'  # Stored in RAM (tmpfs), zero flash wear

CELL_COUNT = 16               # Number of series cells (16S)
BATTERY_CAPACITY = 90.0       # Nominal battery capacity (Ah)

DEFAULT_CVL = 55.2            # Initial CVL before first 0x57 packet arrives (V)
MAX_CHARGE_CURRENT = 25.0     # CCL: Gentle max charge current (~0.28C) (A)
TAPER_CHARGE_CURRENT = 4.0    # Reduced CCL when highest cell reaches taper threshold (A)
MAX_DISCHARGE_CURRENT = 45.0  # DCL: Gentle max discharge current (0.5C) (A)

# Cell and temperature protection thresholds
CELL_TAPER_START = 3.42       # Start reducing charge current for balancing (V)
CELL_OV_CUTOFF = 3.55         # Reduce charge current to 0A above this voltage (V)
CELL_OV_ALARM = 3.65          # High cell voltage alarm threshold (V)
CELL_UV_CUTOFF = 2.95         # Reduce discharge current to 0A below this voltage (V)
CELL_UV_ALARM = 2.80          # Low cell voltage alarm threshold (V)

CELL_IMBALANCE_WARN = 0.15    # Cell imbalance warning threshold (V)
CELL_IMBALANCE_ALARM = 0.25   # Cell imbalance alarm threshold (V)

TEMP_MIN_CHARGE = 0.0         # Disable charging at or below this temperature (C)
TEMP_MAX_ALARM = 50.0         # High temperature alarm threshold (C)
# =========================================================

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s: %(message)s')

class ChargeryDbusDriver:
    def __init__(self, port):
        self.port = port
        self.buffer = bytearray()
        self.ser = None
        self.last_data_time = time.time()
        self.last_history_save = time.time()
        self.last_ah_time = time.time()

        # Telemetry data
        self.cells = [0.0] * CELL_COUNT
        self.pack_voltage = 0.0
        self.cvl = DEFAULT_CVL
        self.current = 0.0
        self.soc = 0
        self.rem_ah = 0.0
        self.temp_high = 20.0
        self.temp_low = 20.0
        self.mode = 0

        self.got_sys = False
        self.got_cell = False

        # Load persistent RAM history
        self.history = self.load_history()

        # Initialize D-Bus service
        device_name = os.path.basename(port)
        self.dbus = VeDbusService(f'com.victronenergy.battery.{device_name}', register=False)

        # Mandatory Victron management paths
        self.dbus.add_path('/Mgmt/ProcessName', __file__)
        self.dbus.add_path('/Mgmt/ProcessVersion', '1.2.0')
        self.dbus.add_path('/Mgmt/Connection', f'Serial {port}')
        self.dbus.add_path('/DeviceInstance', 288)
        self.dbus.add_path('/ProductId', 0xB009)
        self.dbus.add_path('/ProductName', 'Chargery BMS')
        self.dbus.add_path('/CustomName', 'Chargery BMS 16S')
        self.dbus.add_path('/FirmwareVersion', '1.25')
        self.dbus.add_path('/Connected', 1)
        self.dbus.add_path('/SystemSwitch', 1)

        # Core battery metrics (Main screen)
        self.dbus.add_path('/Dc/0/Voltage', None, gettextcallback=lambda p, v: f'{v:.2f}V')
        self.dbus.add_path('/Dc/0/Current', None, gettextcallback=lambda p, v: f'{v:.1f}A')
        self.dbus.add_path('/Dc/0/Power', None, gettextcallback=lambda p, v: f'{v:.0f}W')
        self.dbus.add_path('/Dc/0/Temperature', None, gettextcallback=lambda p, v: f'{v:.1f}C')
        self.dbus.add_path('/Soc', None, gettextcallback=lambda p, v: f'{v:.0f}%')
        self.dbus.add_path('/TimeToGo', None)
        self.dbus.add_path('/Capacity', BATTERY_CAPACITY)
        self.dbus.add_path('/InstalledCapacity', BATTERY_CAPACITY)
        self.dbus.add_path('/ConsumedAmphours', 0.0, gettextcallback=lambda p, v: f'{v:.1f}Ah')

        # DVCC limits (Parameters menu)
        self.dbus.add_path('/Info/MaxChargeVoltage', self.cvl, gettextcallback=lambda p, v: f'{v:.1f}V')
        self.dbus.add_path('/Info/MaxChargeCurrent', MAX_CHARGE_CURRENT, gettextcallback=lambda p, v: f'{v:.1f}A')
        self.dbus.add_path('/Info/MaxDischargeCurrent', MAX_DISCHARGE_CURRENT, gettextcallback=lambda p, v: f'{v:.1f}A')
        self.dbus.add_path('/Info/BatteryLowVoltage', round(CELL_UV_CUTOFF * CELL_COUNT, 1))
        self.dbus.add_path('/Info/ChargeRequest', 0)

        # IO status flags
        self.dbus.add_path('/Io/AllowToCharge', 1)
        self.dbus.add_path('/Io/AllowToDischarge', 1)

        # Cell and temperature summary (Details menu)
        self.dbus.add_path('/System/NrOfCellsPerBattery', CELL_COUNT)
        self.dbus.add_path('/System/NrOfModulesOnline', 1)
        self.dbus.add_path('/System/NrOfModulesOffline', 0)
        self.dbus.add_path('/System/NrOfModulesBlockingCharge', 0)
        self.dbus.add_path('/System/NrOfModulesBlockingDischarge', 0)
        self.dbus.add_path('/System/MinCellVoltage', None, gettextcallback=lambda p, v: f'{v:.3f}V')
        self.dbus.add_path('/System/MaxCellVoltage', None, gettextcallback=lambda p, v: f'{v:.3f}V')
        self.dbus.add_path('/System/MinVoltageCellId', '0101')
        self.dbus.add_path('/System/MaxVoltageCellId', '0101')
        self.dbus.add_path('/System/MinCellTemperature', None, gettextcallback=lambda p, v: f'{v:.0f}C')
        self.dbus.add_path('/System/MaxCellTemperature', None, gettextcallback=lambda p, v: f'{v:.0f}C')
        self.dbus.add_path('/System/MinTemperatureCellId', '0101')
        self.dbus.add_path('/System/MaxTemperatureCellId', '0102')

        # Individual cell voltages (VRM & Details menu)
        for i in range(1, CELL_COUNT + 1):
            self.dbus.add_path(f'/Voltages/Cell{i}', None, gettextcallback=lambda p, v: f'{v:.3f}V')
        self.dbus.add_path('/Voltages/Sum', None, gettextcallback=lambda p, v: f'{v:.2f}V')
        self.dbus.add_path('/Voltages/Diff', None, gettextcallback=lambda p, v: f'{v:.3f}V')

        # Alarm flags (0 = OK, 1 = Warning, 2 = Alarm)
        self.dbus.add_path('/Alarms/LowVoltage', 0)
        self.dbus.add_path('/Alarms/HighVoltage', 0)
        self.dbus.add_path('/Alarms/LowCellVoltage', 0)
        self.dbus.add_path('/Alarms/HighCellVoltage', 0)
        self.dbus.add_path('/Alarms/CellImbalance', 0)
        self.dbus.add_path('/Alarms/HighTemperature', 0)
        self.dbus.add_path('/Alarms/LowTemperature', 0)
        self.dbus.add_path('/Alarms/InternalFailure', 0)

        # History menu paths
        self.dbus.add_path('/History/DeepestDischarge', self.history['deepest_discharge'], gettextcallback=lambda p, v: f'{v:.1f}Ah')
        self.dbus.add_path('/History/LastDischarge', self.history['last_discharge'], gettextcallback=lambda p, v: f'{v:.1f}Ah')
        self.dbus.add_path('/History/ChargeCycles', int(self.history['charge_cycles']))
        self.dbus.add_path('/History/TotalAhDrawn', self.history['total_ah_drawn'], gettextcallback=lambda p, v: f'{v:.1f}Ah')
        self.dbus.add_path('/History/MinimumVoltage', self.history['min_voltage'], gettextcallback=lambda p, v: f'{v:.2f}V')
        self.dbus.add_path('/History/MaximumVoltage', self.history['max_voltage'], gettextcallback=lambda p, v: f'{v:.2f}V')
        self.dbus.add_path('/History/MinimumCellVoltage', self.history['min_cell_voltage'], gettextcallback=lambda p, v: f'{v:.3f}V')
        self.dbus.add_path('/History/MaximumCellVoltage', self.history['max_cell_voltage'], gettextcallback=lambda p, v: f'{v:.3f}V')

        # Register service on D-Bus
        self.dbus.register()

    def load_history(self):
        default_hist = {
            'deepest_discharge': 0.0,
            'last_discharge': 0.0,
            'charge_cycles': 0.0,
            'total_ah_drawn': 0.0,
            'min_voltage': 99.9,
            'max_voltage': 0.0,
            'min_cell_voltage': 5.0,
            'max_cell_voltage': 0.0
        }
        try:
            if os.path.exists(HISTORY_FILE):
                with open(HISTORY_FILE, 'r') as f:
                    data = json.load(f)
                    default_hist.update(data)
        except Exception as e:
            logging.warning(f'Could not load history file: {e}')
        return default_hist

    def save_history(self):
        try:
            with open(HISTORY_FILE, 'w') as f:
                json.dump(self.history, f, indent=2)
            self.last_history_save = time.time()
        except Exception as e:
            logging.error(f'Failed to save history file: {e}')

###

    def connect_serial(self):
        try:
            if self.ser and self.ser.is_open:
                self.ser.close()
            self.ser = serial.Serial(
                port=self.port,
                baudrate=BAUD_RATE,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=0.05,
                rtscts=False,
                dsrdtr=False
            )
            self.ser.reset_input_buffer()
            logging.info(f'Connected to {self.port}')
            return True
        except Exception as e:
            logging.error(f'Failed to open serial port {self.port}: {e}')
            return False

    def parse_packet(self, pkt):
        cmd = pkt[2]
        length = pkt[3]

        # Packet 0x56: Cell voltages and remaining Ah
        if cmd == 0x56 and length >= (4 + CELL_COUNT * 2 + 2):
            raw_cells = []
            for i in range(CELL_COUNT):
                offset = 4 + i * 2
                mv = struct.unpack('>H', pkt[offset:offset+2])[0]
                raw_cells.append(round(mv / 1000.0, 3))

            # Remaining capacity (Ah * 10) immediately follows cell voltages
            ah_offset = 4 + CELL_COUNT * 2
            if length >= ah_offset + 5:
                rem_ah_raw = struct.unpack('>H', pkt[ah_offset:ah_offset+2])[0]
                self.rem_ah = rem_ah_raw / 10.0

            self.cells = raw_cells
            self.pack_voltage = round(sum(self.cells), 2)
            self.got_cell = True

        # Packet 0x57: System data (End cell voltage, mode, current, temperatures, SOC)
        elif cmd == 0x57 and length >= 15:
            # Read target end cell voltage set in BMS menu (mV) and calculate pack CVL
            end_cell_mv = struct.unpack('>H', pkt[4:6])[0]
            if 3200 <= end_cell_mv <= 3650:
                self.cvl = round((end_cell_mv / 1000.0) * CELL_COUNT, 1)

            # 0 = Discharge, 1 = Charge, 2 = Storage/Idle
            self.mode = pkt[6]
            amps_raw = struct.unpack('>H', pkt[7:9])[0] / 10.0

            if self.mode == 1:
                self.current = amps_raw
            elif self.mode == 0:
                self.current = -amps_raw
            else:
                # Handle small discharge currents reported under Storage mode
                self.current = -amps_raw if self.pack_voltage < (self.cvl - 0.5) else amps_raw

            # Temperature is signed int16 (handles sub-zero values)
            self.temp_high = struct.unpack('>h', pkt[9:11])[0] / 10.0
            self.temp_low = struct.unpack('>h', pkt[11:13])[0] / 10.0
            self.soc = pkt[13]
            self.got_sys = True

    def read_serial(self):
        if not self.ser or not self.ser.is_open:
            if not self.connect_serial():
                return True

        try:
            data = self.ser.read(256)
            if data:
                self.buffer.extend(data)
        except Exception as e:
            logging.error(f'UART read error: {e}')
            self.ser.close()
            return True

        # Parse ring buffer
        while len(self.buffer) >= 5:
            if self.buffer[0] != 0x24 or self.buffer[1] != 0x24:
                del self.buffer[0]
                continue

            pkt_len = self.buffer[3]
            if pkt_len < 6 or pkt_len > 80:
                del self.buffer[0:2]
                continue

            if len(self.buffer) < pkt_len:
                break

            packet = bytes(self.buffer[:pkt_len])
            checksum = sum(packet[:-1]) & 0xFF

            if checksum == packet[-1]:
                self.parse_packet(packet)
                self.last_data_time = time.time()
                del self.buffer[:pkt_len]
            else:
                del self.buffer[0:2]

        # Watchdog: save RAM history and exit if no data received for 10s
        if time.time() - self.last_data_time > 10:
            logging.error('No data from BMS for over 10 seconds, restarting...')
            self.save_history()
            sys.exit(1)

        if self.got_sys and self.got_cell:
            self.update_dbus()

        return True

    def update_dbus(self):
        now = time.time()
        dt_hours = (now - self.last_ah_time) / 3600.0
        self.last_ah_time = now

        min_v = min(self.cells)
        max_v = max(self.cells)
        min_idx = self.cells.index(min_v) + 1
        max_idx = self.cells.index(max_v) + 1
        diff_v = round(max_v - min_v, 3)

        consumed_ah = round(max(0.0, BATTERY_CAPACITY - self.rem_ah), 1)

        # Core metrics
        self.dbus['/Dc/0/Voltage'] = self.pack_voltage
        self.dbus['/Dc/0/Current'] = round(self.current, 1)
        self.dbus['/Dc/0/Power'] = round(self.pack_voltage * self.current, 0)
        self.dbus['/Dc/0/Temperature'] = round(self.temp_high, 1)
        self.dbus['/Soc'] = self.soc
        self.dbus['/ConsumedAmphours'] = consumed_ah

        # TimeToGo calculation (seconds remaining during discharge)
        if self.current < -0.2 and self.rem_ah > 0:
            ttg = int((self.rem_ah / abs(self.current)) * 3600)
            self.dbus['/TimeToGo'] = min(ttg, 864000)  # Cap at 10 days
        else:
            self.dbus['/TimeToGo'] = None

        # Cells and temperatures
        self.dbus['/System/MinCellVoltage'] = min_v
        self.dbus['/System/MaxCellVoltage'] = max_v
        self.dbus['/System/MinVoltageCellId'] = f'01{min_idx:02d}'
        self.dbus['/System/MaxVoltageCellId'] = f'01{max_idx:02d}'
        self.dbus['/System/MinCellTemperature'] = round(self.temp_low, 0)
        self.dbus['/System/MaxCellTemperature'] = round(self.temp_high, 0)

        for i, v in enumerate(self.cells, start=1):
            self.dbus[f'/Voltages/Cell{i}'] = v
        self.dbus['/Voltages/Sum'] = self.pack_voltage
        self.dbus['/Voltages/Diff'] = diff_v

        # Dynamic DVCC limits with taper charge for balancing
        if max_v >= CELL_OV_CUTOFF or self.temp_low <= TEMP_MIN_CHARGE:
            ccl = 0.0
            allow_charge = 0
        elif max_v >= CELL_TAPER_START:
            ccl = TAPER_CHARGE_CURRENT
            allow_charge = 1
        else:
            ccl = MAX_CHARGE_CURRENT
            allow_charge = 1

        if min_v <= CELL_UV_CUTOFF:
            dcl = 0.0
            allow_discharge = 0
        else:
            dcl = MAX_DISCHARGE_CURRENT
            allow_discharge = 1

        self.dbus['/Info/MaxChargeVoltage'] = self.cvl
        self.dbus['/Info/MaxChargeCurrent'] = ccl
        self.dbus['/Info/MaxDischargeCurrent'] = dcl
        self.dbus['/Io/AllowToCharge'] = allow_charge
        self.dbus['/Io/AllowToDischarge'] = allow_discharge
        self.dbus['/System/NrOfModulesBlockingCharge'] = 0 if allow_charge else 1
        self.dbus['/System/NrOfModulesBlockingDischarge'] = 0 if allow_discharge else 1

        # Alarms
        self.dbus['/Alarms/HighCellVoltage'] = 2 if max_v >= CELL_OV_ALARM else 0
        self.dbus['/Alarms/LowCellVoltage'] = 2 if min_v <= CELL_UV_ALARM else 0
        self.dbus['/Alarms/HighTemperature'] = 2 if self.temp_high >= TEMP_MAX_ALARM else 0
        self.dbus['/Alarms/LowTemperature'] = 2 if self.temp_low <= TEMP_MIN_CHARGE else 0

        if diff_v >= CELL_IMBALANCE_ALARM:
            self.dbus['/Alarms/CellImbalance'] = 2
        elif diff_v >= CELL_IMBALANCE_WARN:
            self.dbus['/Alarms/CellImbalance'] = 1
        else:
            self.dbus['/Alarms/CellImbalance'] = 0

        # Update History stats in RAM
        if self.current < 0 and 0 < dt_hours < 1.0:
            drawn = abs(self.current) * dt_hours
            self.history['total_ah_drawn'] += drawn
            self.history['charge_cycles'] = self.history['total_ah_drawn'] / BATTERY_CAPACITY

        if consumed_ah > 0.5:
            self.history['last_discharge'] = consumed_ah
            if consumed_ah > self.history['deepest_discharge']:
                self.history['deepest_discharge'] = consumed_ah

        if 30.0 < self.pack_voltage < self.history['min_voltage']:
            self.history['min_voltage'] = self.pack_voltage
        if self.pack_voltage > self.history['max_voltage']:
            self.history['max_voltage'] = self.pack_voltage
        if 2.0 < min_v < self.history['min_cell_voltage']:
            self.history['min_cell_voltage'] = min_v
        if max_v > self.history['max_cell_voltage']:
            self.history['max_cell_voltage'] = max_v

        self.dbus['/History/DeepestDischarge'] = round(self.history['deepest_discharge'], 1)
        self.dbus['/History/LastDischarge'] = round(self.history['last_discharge'], 1)
        self.dbus['/History/ChargeCycles'] = int(self.history['charge_cycles'])
        self.dbus['/History/TotalAhDrawn'] = round(self.history['total_ah_drawn'], 1)
        self.dbus['/History/MinimumVoltage'] = round(self.history['min_voltage'], 2)
        self.dbus['/History/MaximumVoltage'] = round(self.history['max_voltage'], 2)
        self.dbus['/History/MinimumCellVoltage'] = round(self.history['min_cell_voltage'], 3)
        self.dbus['/History/MaximumCellVoltage'] = round(self.history['max_cell_voltage'], 3)

        # Save history to RAM (tmpfs) every 5 minutes
        if now - self.last_history_save > 300:
            self.save_history()

if __name__ == '__main__':
    driver = ChargeryDbusDriver(SERIAL_PORT)

    def handle_sigterm(signum, frame):
        driver.save_history()
        sys.exit(0)

    signal.signal(signal.SIGTERM, handle_sigterm)
    signal.signal(signal.SIGINT, handle_sigterm)

    GLib.timeout_add(250, driver.read_serial)
    mainloop = GLib.MainLoop()
    mainloop.run()
