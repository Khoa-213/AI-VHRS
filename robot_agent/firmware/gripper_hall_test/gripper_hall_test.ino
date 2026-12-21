// AI-VHRS · Test mạch cảm biến Hall gripper (KY-035 -> ADS1115 -> ESP32 DevKit V1)
// CHỈ ĐỂ KIỂM TRA MẠCH. Đây KHÔNG phải firmware của agent (chưa gửi khung $F,...*cs).
// Không cần thư viện ngoài: đọc ADS1115 trực tiếp qua Wire.
//
// Đấu dây: GRIPPER_HALL_WIRING.pdf. SDA = GPIO21 (D21), SCL = GPIO22 (D22), ADS1115 ADDR -> GND (0x48).
// Serial Monitor: 115200 baud. Lệnh gõ vào ô gửi:
//   z  = lấy giá trị hiện tại làm mốc 0 (bút đang nhấc)
//   r  = xoá min/max
//   f  = in nhanh 50 Hz / s = in chậm 5 Hz

#include <Wire.h>

static const int PIN_SDA = 21;
static const int PIN_SCL = 22;
static const uint8_t ADS_ADDR = 0x48;

// Config ADS1115: start single-shot | PGA ±4.096 V | single-shot mode | 860 SPS | comparator off
static const uint16_t CFG_BASE = 0x8000 | 0x0200 | 0x0100 | 0x00E0 | 0x0003;
static const uint16_t MUX_A0 = 0x4000;  // AIN0 so với GND
static const uint16_t MUX_A1 = 0x5000;  // AIN1 so với GND
static const float LSB_V = 4.096f / 32768.0f;  // 125 µV / đơn vị

bool adsOk = false;
int16_t zeroRaw = 0;
bool zeroSet = false;
int16_t minRaw = 32767, maxRaw = -32768;
uint32_t periodMs = 200;

bool writeReg(uint8_t reg, uint16_t val) {
  Wire.beginTransmission(ADS_ADDR);
  Wire.write(reg);
  Wire.write(val >> 8);
  Wire.write(val & 0xFF);
  return Wire.endTransmission() == 0;
}

bool readReg(uint8_t reg, uint16_t &val) {
  Wire.beginTransmission(ADS_ADDR);
  Wire.write(reg);
  if (Wire.endTransmission() != 0) return false;
  if (Wire.requestFrom(ADS_ADDR, (uint8_t)2) != 2) return false;
  val = ((uint16_t)Wire.read() << 8) | Wire.read();
  return true;
}

// Đọc một kênh. Trả về false nếu I2C lỗi hoặc quá thời gian.
bool readChannel(uint16_t mux, int16_t &raw) {
  if (!writeReg(0x01, CFG_BASE | mux)) return false;
  uint32_t t0 = millis();
  uint16_t cfg = 0;
  do {
    if (!readReg(0x01, cfg)) return false;
    if (millis() - t0 > 10) return false;
  } while ((cfg & 0x8000) == 0);  // bit OS = 1 khi chuyển đổi xong
  uint16_t v;
  if (!readReg(0x00, v)) return false;
  raw = (int16_t)v;
  return true;
}

void i2cScan() {
  Serial.println(F("--- Quét I2C ---"));
  int found = 0;
  for (uint8_t a = 1; a < 127; a++) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) {
      Serial.printf("  Thấy thiết bị ở 0x%02X%s\n", a, a == ADS_ADDR ? "  <- ADS1115 (đúng)" : "");
      found++;
    }
  }
  if (!found) Serial.println(F("  KHÔNG thấy thiết bị nào: kiểm tra SDA/SCL (D21/D22), VDD, GND của ADS1115."));
  adsOk = false;
  Wire.beginTransmission(ADS_ADDR);
  adsOk = (Wire.endTransmission() == 0);
  if (found && !adsOk) Serial.println(F("  Có thiết bị nhưng không ở 0x48: kiểm tra chân ADDR đã nối GND chưa."));
}

void setup() {
  Serial.begin(115200);
  delay(800);
  Serial.println();
  Serial.println(F("=== AI-VHRS test cảm biến Hall gripper ==="));
  Wire.begin(PIN_SDA, PIN_SCL);
  Wire.setClock(400000);
  i2cScan();
  Serial.println(F("Cột: A0_raw  A0_V  A1_V(nguồn)  tỉ_lệ(A0/A1)  delta_từ_mốc0  min  max"));
  Serial.println(F("Lệnh: z = đặt mốc 0, r = xoá min/max, f = nhanh, s = chậm"));
}

void handleSerial() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == 'z') { zeroSet = false; Serial.println(F("# đặt mốc 0 ở mẫu kế tiếp")); }
    else if (c == 'r') { minRaw = 32767; maxRaw = -32768; Serial.println(F("# đã xoá min/max")); }
    else if (c == 'f') { periodMs = 20; }
    else if (c == 's') { periodMs = 200; }
  }
}

void loop() {
  handleSerial();
  static uint32_t last = 0;
  if (millis() - last < periodMs) return;
  last = millis();

  if (!adsOk) {
    static uint32_t lastScan = 0;
    if (millis() - lastScan > 3000) { lastScan = millis(); i2cScan(); }
    return;
  }

  int16_t a0, a1;
  if (!readChannel(MUX_A0, a0) || !readChannel(MUX_A1, a1)) {
    Serial.println(F("! Lỗi đọc I2C (dây lỏng?). Quét lại..."));
    adsOk = false;
    return;
  }
  if (!zeroSet) { zeroRaw = a0; zeroSet = true; }
  if (a0 < minRaw) minRaw = a0;
  if (a0 > maxRaw) maxRaw = a0;

  float v0 = a0 * LSB_V, v1 = a1 * LSB_V;
  float ratio = (a1 > 0) ? (float)a0 / a1 : 0.0f;
  Serial.printf("%6d  %.3f V  %.3f V  %.4f  %+6d  %6d  %6d", a0, v0, v1, ratio, a0 - zeroRaw, minRaw, maxRaw);
  if (v1 < 3.0f || v1 > 3.6f) Serial.print(F("  ! A1 không ~3,3 V: kiểm tra dây W3"));
  if (v0 < 0.2f) Serial.print(F("  ! A0 ~0 V: kiểm tra dây W8 (S->A0) và nguồn KY-035"));
  if (v0 > 3.0f) Serial.print(F("  ! A0 gần trần: nam châm quá gần/quá mạnh"));
  Serial.println();
}
