#!/usr/bin/env python3
import os
import sys
import time
import struct
import serial

PORT = '/dev/ttyChargery'
SERVICE = '/service/dbus-chargery'

service_was_up = os.system(f'svstat {SERVICE} 2>/dev/null | grep -q "up ("') == 0
if service_was_up:
    os.system(f'svc -d {SERVICE}')
    time.sleep(0.3)

ser = None
try:
    ser = serial.Serial(PORT, 115200, timeout=0.1, rtscts=False, dsrdtr=False)
    buf = bytearray()
    print('\033[2J\033[HWaiting for BMS data... (Press Ctrl+C to exit)')

    while True:
        buf.extend(ser.read(256))
        while len(buf) >= 5:
            if buf[0] != 0x24 or buf[1] != 0x24:
                del buf[0]
                continue
            plen = buf[3]
            if plen < 6 or plen > 80:
                del buf[0:2]
                continue
            if len(buf) < plen:
                break
            pkt = bytes(buf[:plen])
            del buf[:plen]
            if (sum(pkt[:-1]) & 0xFF) == pkt[-1] and pkt[2] == 0x56 and plen >= 37:
                cells = [struct.unpack('>H', pkt[4+i*2:6+i*2])[0] / 1000.0 for i in range(16)]
                total_v = sum(cells)
                avg_v = total_v / 16.0
                min_v, max_v = min(cells), max(cells)
                lines = [
                    f'Chargery BMS 16S Live Monitor  [{time.strftime("%H:%M:%S")}]  (Ctrl+C to exit)',
                    '-' * 94
                ]
                for i in range(8):
                    c1, v1 = i + 1, cells[i]
                    c2, v2 = i + 9, cells[i + 8]
                    corr1 = round((avg_v - v1) * 1000)
                    corr2 = round((avg_v - v2) * 1000)
                    adj1 = v1 + corr1 / 1000.0
                    adj2 = v2 + corr2 / 1000.0
                    m1 = ' <MIN' if v1 == min_v else (' <MAX' if v1 == max_v else '     ')
                    m2 = ' <MIN' if v2 == min_v else (' <MAX' if v2 == max_v else '     ')
                    lines.append(
                        f'Cell {c1:2d}: {v1:.3f} V ({corr1:+4d} mV) -> {adj1:.3f} V{m1}  |  '
                        f'Cell {c2:2d}: {v2:.3f} V ({corr2:+4d} mV) -> {adj2:.3f} V{m2}'
                    )
                lines.extend([
                    '-' * 94,
                    f'Total: {total_v:.2f} V  |  Avg: {avg_v:.3f} V  |  Diff: {(max_v - min_v)*1000:.0f} mV',
                    f'Min:   {min_v:.3f} V  |  Max: {max_v:.3f} V'
                ])
                sys.stdout.write('\033[H' + '\n'.join(lines) + '\033[J\n')
                sys.stdout.flush()
except KeyboardInterrupt:
    print('\nStopped by user.')
finally:
    if ser and ser.is_open:
        ser.close()
    if service_was_up:
        os.system(f'svc -u {SERVICE}')
        print('Service dbus-chargery resumed.')
