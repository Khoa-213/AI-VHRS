// AI-VHRS · Firmware cảm biến Hall của gripper (KY-035 / 49E -> ADS1115 -> ESP32 DevKit V1 -> USB máy trạm)
//
// Việc của firmware này: đọc ADS1115, gửi số ĐO THÔ cho Robot Agent. Nó KHÔNG tính lực và KHÔNG giữ bảng hiệu chuẩn:
// đổi Hall -> Newton là việc của agent (vhrs_agent/gripper.py), nơi bảng hiệu chuẩn có phiên bản và gắn được vào từng
// lần chạy. Firmware cũng KHÔNG phải thiết bị an toàn: nó không nối vào mạch E-Stop và không điều khiển robot.
//
// Đấu dây: ../../GRIPPER_HALL_WIRING.pdf (SDA = GPIO21, SCL = GPIO22, ADS1115 ở 0x48, A0 = Hall, A1 = nguồn 3,3 V).
// Không cần thư viện ngoài. Arduino IDE: board "ESP32 Dev Module", 115200 baud. PlatformIO: xem platformio.ini.
//
// Giao thức (ASCII, mỗi dòng một khung, cs = XOR mọi ký tự giữa '$' và '*', 2 chữ số hex hoa):
//   $H,<proto>,<device_id>,<fw>,<rate_hz>,<boot_id>*cs   lúc khởi động, mỗi giây một lần, và khi nhận lệnh '?'
//   $R,<seq>,<t_ms>,<a0>,<a1>,<flags>*cs                 mỗi mẫu. a0 = Hall, a1 = nguồn (số đếm ADS1115, 125 µV/đơn vị)
//   $E,<NAME>,<arg>*cs                                   sự kiện: BOOT, ADC_FAIL, ADC_OK, RATE, BAD_CMD
// flags của $R: bit0 = mẫu KHÔNG hợp lệ (đọc I2C lỗi; a0/a1 khi đó vô nghĩa), bit1 = a0 sát trần/sàn thang đo,
//               bit2 = nguồn a1 ngoài khoảng 3,0–3,6 V, bit3 = vòng lặp trễ (mẫu này muộn hơn một chu kỳ).
// Lệnh (agent -> thiết bị, một dòng): "?" gửi lại $H; "r<hz>" đổi tần số gửi (10..200).
//
// boot_id đổi mỗi lần khởi động: agent nhận ra ESP32 vừa restart (seq quay về 0) thay vì coi là gói cũ.
// Khi ADC lỗi, firmware vẫn gửi khung với bit0 = 1: im lặng và "lực bằng 0" là hai thứ agent không được nhầm.

#include <Wire.h>

#define FW_VERSION "1.0.0"
#define PROTO 2

static const int PIN_SDA = 21;
static const int PIN_SCL = 22;
static const uint8_t ADS_ADDR = 0x48;

// ADS1115: start single-shot | PGA ±4,096 V | single-shot | 860 SPS | comparator off (như sketch thử mạch đã chạy)
static const uint16_t CFG_BASE = 0x8000 | 0x0200 | 0x0100 | 0x00E0 | 0x0003;
static const uint16_t MUX_A0 = 0x4000;
static const uint16_t MUX_A1 = 0x5000;
static const int16_t RAW_PER_VOLT = 8000;          // 1 V = 8000 đơn vị ở PGA ±4,096 V
static const int16_t CLIP_HIGH = 24000;            // 3,0 V: theo bước kiểm tra 4 trong sơ đồ đấu dây
static const int16_t CLIP_LOW = 1600;              // 0,2 V: theo cảnh báo của sketch thử mạch
static const int16_t SUPPLY_MIN = 24000, SUPPLY_MAX = 28800;   // 3,0–3,6 V

static const uint8_t F_INVALID = 1, F_CLIP = 2, F_SUPPLY = 4, F_LATE = 8;

uint32_t rateHz = 100;
uint32_t periodUs = 10000;
uint32_t seq = 0;
uint32_t bootId = 0;
bool adsOk = false;
char deviceId[20];
char cmd[16];
uint8_t cmdLen = 0;

void sendFrame(const char *body) {
  uint8_t cs = 0;
  for (const char *p = body; *p; p++) cs ^= (uint8_t)*p;
  Serial.printf("$%s*%02X\n", body, cs);
}

void sendHello() {
  char b[80];
  snprintf(b, sizeof(b), "H,%d,%s,%s,%lu,%lu", PROTO, deviceId, FW_VERSION, (unsigned long)rateHz, (unsigned long)bootId);
  sendFrame(b);
}

void sendEvent(const char *name, long arg) {
  char b[48];
  snprintf(b, sizeof(b), "E,%s,%ld", name, arg);
  sendFrame(b);
}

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

// Một lần chuyển đổi (~1,2 ms ở 860 SPS). false = I2C lỗi hoặc quá 5 ms.
bool readChannel(uint16_t mux, int16_t &raw) {
  if (!writeReg(0x01, CFG_BASE | mux)) return false;
  uint32_t t0 = micros();
  uint16_t cfg = 0;
  do {
    if (micros() - t0 > 5000) return false;
    if (!readReg(0x01, cfg)) return false;
  } while ((cfg & 0x8000) == 0);
  uint16_t v;
  if (!readReg(0x00, v)) return false;
  raw = (int16_t)v;
  return true;
}

bool probeAds() {
  Wire.beginTransmission(ADS_ADDR);
  return Wire.endTransmission() == 0;
}

void setRate(uint32_t hz) {
  // Hai lần chuyển đổi mỗi mẫu (~3 ms cả I2C) nên trần là 200 Hz; sàn 10 Hz để agent không coi là mất tín hiệu nhầm.
  if (hz < 10 || hz > 200) { sendEvent("BAD_CMD", (long)hz); return; }
  rateHz = hz;
  periodUs = 1000000UL / hz;
  sendEvent("RATE", (long)hz);
  sendHello();
}

void handleLine() {
  cmd[cmdLen] = 0;
  if (cmdLen == 0) return;
  if (cmd[0] == '?') sendHello();
  else if (cmd[0] == 'r') setRate((uint32_t)atol(cmd + 1));
  else sendEvent("BAD_CMD", (long)cmd[0]);
}

void handleSerial() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') { handleLine(); cmdLen = 0; }
    else if (cmdLen < sizeof(cmd) - 1) cmd[cmdLen++] = c;
    else cmdLen = 0;                                   // dòng quá dài: bỏ
  }
}

void setup() {
  Serial.begin(115200);
  delay(300);
  uint64_t mac = ESP.getEfuseMac();
  snprintf(deviceId, sizeof(deviceId), "esp32-%06lX", (unsigned long)((mac >> 24) & 0xFFFFFF));
  bootId = esp_random() & 0x7FFFFFFF;
  Wire.begin(PIN_SDA, PIN_SCL);
  Wire.setClock(400000);
  Wire.setTimeOut(20);
  adsOk = probeAds();
  sendEvent("BOOT", (long)esp_reset_reason());
  sendHello();
  if (!adsOk) sendEvent("ADC_FAIL", 0);
}

void loop() {
  static uint32_t nextUs = micros();
  static uint32_t lastHelloMs = 0, lastProbeMs = 0;
  handleSerial();

  uint32_t now = micros();
  if ((int32_t)(now - nextUs) < 0) return;
  uint8_t flags = 0;
  if (now - nextUs > periodUs) { flags |= F_LATE; nextUs = now; }   // trễ hơn một chu kỳ: không gửi bù, chỉ đánh dấu
  nextUs += periodUs;

  int16_t a0 = 0, a1 = 0;
  if (!adsOk && millis() - lastProbeMs > 500) {         // thử lại ADC hai lần mỗi giây
    lastProbeMs = millis();
    if (probeAds()) { adsOk = true; sendEvent("ADC_OK", 0); }
  }
  if (adsOk && !(readChannel(MUX_A0, a0) && readChannel(MUX_A1, a1))) {
    adsOk = false;
    lastProbeMs = millis();
    sendEvent("ADC_FAIL", 1);
  }
  if (!adsOk) { flags |= F_INVALID; a0 = 0; a1 = 0; }
  else {
    if (a0 >= CLIP_HIGH || a0 <= CLIP_LOW) flags |= F_CLIP;
    if (a1 < SUPPLY_MIN || a1 > SUPPLY_MAX) flags |= F_SUPPLY;
  }

  char b[64];
  snprintf(b, sizeof(b), "R,%lu,%lu,%d,%d,%u", (unsigned long)seq++, (unsigned long)millis(), a0, a1, flags);
  sendFrame(b);

  if (millis() - lastHelloMs >= 1000) { lastHelloMs = millis(); sendHello(); }
}
