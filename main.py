import minimalmodbus
import serial
import serial.tools.list_ports
import time
import json
import threading
import sys
import os
from datetime import datetime

# ==========================================
# KONFIGURASI GLOBAL
# ==========================================
GPS_PORT = '/dev/ttyS0'  # Port GPS
GPS_BAUD = 9600

# Shared Memory untuk GPS (Selalu diupdate dengan data terbaru)
current_gps = {
    "lat": 0.0,
    "lng": 0.0,
    "speed_kmh": 0.0,
    "valid": False
}
gps_lock = threading.Lock() # Pengaman Thread (Mencegah Race Condition)

# Variabel State Perekaman
state = 0            # 0: Idle, 1: Recording
session_data = []    # Tempat simpan data JSON
current_filename = "" # Nama file untuk auto-save

# ==========================================
# FUNGSI BACKGROUND: GPS ANTI-DELAY
# ==========================================
def nmea_to_decimal(value, direction):
    try:
        if not value or value == '': return 0.0
        dot_pos = value.find('.')
        if dot_pos == -1: return 0.0
        minutes = float(value[dot_pos-2:])
        degrees = float(value[:dot_pos-2])
        decimal = degrees + (minutes / 60)
        if direction == 'S' or direction == 'W':
            decimal *= -1
        return round(decimal, 6)
    except:
        return 0.0

def gps_thread_loop():
    global current_gps
    buffer = ""
    try:
        ser_gps = serial.Serial(GPS_PORT, GPS_BAUD, timeout=1)
        print(f"[GPS] Thread Started on {GPS_PORT} (Anti-Delay Mode)")
        
        while True:
            if ser_gps.in_waiting > 0:
                try:
                    data_chunk = ser_gps.read(ser_gps.in_waiting).decode('utf-8', errors='ignore')
                    buffer += data_chunk
                    
                    if '\n' in buffer:
                        lines = buffer.split('\n')
                        buffer = lines[-1] # Sisa potongan yang belum ganti baris disimpan
                        
                        # Proses mundur HANYA pada baris yang utuh (semua kecuali yang terakhir)
                        for line in reversed(lines[:-1]):
                            if "RMC" in line:
                                parts = line.split(',')
                                if len(parts) > 6:
                                    status = parts[2]
                                    if status == 'A':
                                        with gps_lock:
                                            # Update global variable dengan data SATU DETIK TERAKHIR
                                            current_gps["lat"] = nmea_to_decimal(parts[3], parts[4])
                                            current_gps["lng"] = nmea_to_decimal(parts[5], parts[6])
                                            current_gps["speed_kmh"] = float(parts[7] or 0) * 1.852
                                            current_gps["valid"] = True
                                        break # Selesai, hiraukan data lama di atasnya
                                    elif status == 'V':
                                        with gps_lock:
                                            current_gps["valid"] = False
                                        break
                except Exception:
                    pass
            time.sleep(0.1)
    except Exception as e:
        print(f"[GPS ERR] {e}")

# ==========================================
# FUNGSI AUTO-DETECT USB (SENSOR & ESP32)
# ==========================================
def get_port_by_keyword(keyword):
    ports = serial.tools.list_ports.comports()
    for port in ports:
        full_info = f"{port.description} {port.hwid}".upper()
        if keyword.upper() in full_info:
            return port.device
    return None

# ==========================================
# SETUP UTAMA
# ==========================================
print("=== AGRI-WAND SYSTEM INITIALIZING ===")

# Buat folder penyimpanan data jika belum ada
if not os.path.exists("data"):
    os.makedirs("data")
    print("[OK] Folder 'data/' berhasil dibuat.")

# 1. Jalankan GPS Latar Belakang
t = threading.Thread(target=gps_thread_loop)
t.daemon = True
t.start()

# 2. Cari Port ESP32 & Modbus
LCD_PORT = get_port_by_keyword("CP2102")
SENSOR_PORT = get_port_by_keyword("USB Serial")

if not LCD_PORT:
    print("[FATAL] ESP32 (LCD) tidak ditemukan! Cek kabel.")
    sys.exit()
if not SENSOR_PORT:
    print("[FATAL] Sensor Soil 8-in-1 tidak ditemukan! Cek kabel.")
    sys.exit()

print(f"[OK] ESP32 terdeteksi di {LCD_PORT}")
print(f"[OK] SENSOR terdeteksi di {SENSOR_PORT}")

# 3. Koneksi Alat
try:
    ser_esp = serial.Serial(LCD_PORT, 9600, timeout=1)
    
    sensor = minimalmodbus.Instrument(SENSOR_PORT, 1)
    sensor.serial.baudrate = 9600 # Sesuai request Anda sebelumnya
    sensor.serial.bytesize = 8
    sensor.serial.parity = serial.PARITY_NONE
    sensor.serial.stopbits = 1
    sensor.serial.timeout = 0.5
    sensor.mode = minimalmodbus.MODE_RTU
except Exception as e:
    print(f"[CONN ERR] {e}")
    sys.exit()

print("--- SISTEM SIAP MENERIMA PERINTAH DARI ESP32 ---")

# ==========================================
# LOOP UTAMA (MENUNGGU COMMAND ESP32)
# ==========================================
try:
    while True:
        try:
            # AUTO-RECONNECT ESP32
            if ser_esp is None or not ser_esp.is_open:
                print("[WAIT] Mencoba menyambungkan kembali layar ESP32...")
                time.sleep(2)
                LCD_PORT = get_port_by_keyword("CP2102")
                if LCD_PORT:
                    try:
                        ser_esp = serial.Serial(LCD_PORT, 9600, timeout=1)
                        print(f"[OK] ESP32 berhasil Re-connect di {LCD_PORT}")
                    except Exception:
                        pass
                continue # Lanjut nunggu jika belum berhasil

            if ser_esp.in_waiting > 0:
                cmd = ser_esp.readline().decode('utf-8', errors='ignore').strip()
                print(f">> CMD Diterima: {cmd}")

                # ---------------------------------------------
                # COMMAND 1: START RECORDING
                # ---------------------------------------------
                if cmd == "1":
                    state = 1
                    session_data = []
                    current_filename = os.path.join("data", f"agri_wand_{int(time.time())}.json")
                    ser_esp.write("MSG:REC_STARTED\n".encode('utf-8'))
                    print(f" [STATE] Recording Started. Target File: {current_filename}")

                # ---------------------------------------------
                # COMMAND 2: COLLECT DATA (SENSOR + GPS INSTAN)
                # ---------------------------------------------
                elif cmd == "2":
                    # A. BACA SENSOR TANAH
                    try:
                        val = sensor.read_registers(0, 7, functioncode=3)
                        d_hum  = val[0] * 0.1
                        d_temp = val[1] * 0.1
                        d_ec   = val[2]
                        d_ph   = val[3] * 0.1
                        d_n, d_p, d_k = val[4], val[5], val[6]
                        soil_valid = True
                    except Exception as e:
                        soil_valid = False
                        ser_esp.write("ERR:SOIL_TIMEOUT\n".encode('utf-8'))
                        print(f" [ERR] Gagal baca sensor tanah! ({e})")

                    # B. AMBIL GPS TERBARU DARI MEMORI
                    with gps_lock:
                        d_gps = current_gps.copy()

                    # C. KIRIM FEEDBACK KE LAYAR ESP32
                    if soil_valid:
                        # Format: DATA:T=25.5|H=60.0|PH=7.0|EC=400|N=100|P=50|K=60
                        msg_lcd = (f"DATA:T={d_temp:.1f}|H={d_hum:.1f}|PH={d_ph:.1f}|"
                                   f"EC={d_ec}|N={d_n}|P={d_p}|K={d_k}\n")
                        ser_esp.write(msg_lcd.encode('utf-8'))
                        print(f" [LCD] {msg_lcd.strip()} | GPS: {'OK' if d_gps['valid'] else 'WAIT'}")

                        # D. SIMPAN KE JSON JIKA SEDANG RECORDING (AUTO-SAVE)
                        if state == 1:
                            point = {
                                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                "soil": {
                                    "temp": d_temp, "hum": d_hum, "ph": d_ph,
                                    "ec": d_ec, "n": d_n, "p": d_p, "k": d_k
                                },
                                "location": {
                                    "lat": d_gps["lat"],
                                    "lng": d_gps["lng"],
                                    "valid": d_gps["valid"]
                                }
                            }
                            session_data.append(point)
                            
                            # AUTO-SAVE: Tulis ulang file JSON setiap ada titik baru (mencegah data loss)
                            with open(current_filename, 'w') as f:
                                json.dump(session_data, f, indent=4)
                                
                            print(f" [SAVED] Titik ke-{len(session_data)} diamankan ke {current_filename}")

                # ---------------------------------------------
                # COMMAND 3: STOP & SAVE TO FILE
                # ---------------------------------------------
                elif cmd == "3":
                    if state == 1:
                        if len(session_data) > 0:
                            # Tidak perlu dump lagi karena sudah auto-save. Cukup notifikasi.
                            ser_esp.write(f"MSG:FILE_SAVED\n".encode('utf-8'))
                            print(f" [STATE] Perekaman Selesai. Total tersimpan: {len(session_data)} titik di {current_filename}")
                        else:
                            ser_esp.write("MSG:EMPTY_SESSION\n".encode('utf-8'))
                            print(" [STATE] Sesi dihentikan (Tidak ada data).")
                        
                        state = 0
                        session_data = []
                        current_filename = ""
                    else:
                        ser_esp.write("MSG:NOT_REC\n".encode('utf-8'))

        except serial.SerialException as e:
            print(f"[ERR] Koneksi USB Terputus: {e}")
            if ser_esp:
                ser_esp.close()
                ser_esp = None
            # Tidak usah exit, biarkan looping untuk Re-connect di iterasi berikutnya
        except Exception as e:
            print(f"[LOOP ERROR] {e}")

        time.sleep(0.05)

except KeyboardInterrupt:
    print("\nProgram Dihentikan.")
    ser_esp.close()
