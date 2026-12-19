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
//   $E,<NAME>,<arg>*cs                                   sự kiện: BOOT, ADC_FAIL, ADC_OK, RATE, BAD_CMD, I2C_FOUND, I2C_NONE
// flags của $R: bit0 = mẫu KHÔNG hợp lệ (đọc I2C lỗi; a0/a1 khi đó vô nghĩa), bit1 = a0 sát trần/sàn thang đo,
//               bit2 = nguồn a1 ngoài khoảng 3,0–3,6 V, bit3 = vòng lặp trễ (mẫu này muộn hơn một chu kỳ).
// Lệnh (agent -> thiết bị, một dòng): "?" gửi lại $H; "r<hz>" đổi tần số gửi (10..200); "i" quét bus I2C;
// "d" tự kiểm tra ADS1115 (chỉ dùng khi chẩn đoán trên bàn: nó chiếm bus khoảng 2 giây, các mẫu $R bị trễ).
// Kết quả của "d" là các dòng $D (xem diagnose() bên dưới); agent không dùng chúng.
// Quét I2C (tự chạy lúc khởi động nếu không thấy ADS1115, và khi gõ "i"): mỗi thiết bị trả lời cho một dòng
// $E,I2C_FOUND,<địa chỉ thập phân> (ADS1115 đúng là 72 = 0x48); không có thiết bị nào thì $E,I2C_NONE,0.
// Serial Monitor phải đặt "Newline" (không phải "No Line Ending") thì lệnh mới được nhận.
//
// boot_id đổi mỗi lần khởi động: agent nhận ra ESP32 vừa restart (seq quay về 0) thay vì coi là gói cũ.
// Khi ADC lỗi, firmware vẫn gửi khung với bit0 = 1: im lặng và "lực bằng 0" là hai thứ agent không được nhầm.

#include <Wire.h>

#define FW_VERSION "1.0.3"
#define PROTO 2

static const int PIN_SDA = 21;
static const int PIN_SCL = 22;
static const uint8_t ADS_ADDR = 0x48;

// ADS1115: start single-shot | PGA ±4,096 V | single-shot | 860 SPS | comparator off (như sketch thử mạch đã chạy)
static const uint16_t CFG_BASE = 0x8000 | 0x0200 | 0x0100 | 0x00E0 | 0x0003;
static const uint16_t MUX_A0 = 0x4000;
static const uint16_t MUX_A1 = 0x5000;
static const int16_t RAW_PER_VOLT = 8000;          // 1 V = 8000 đơn vị ở PGA ±4,096 V
// Trần của 49E đi theo nguồn: đo 2026-12-09 hai lần, a1 - a0 lúc bão hoà = 5779 (a1 26225) và 5775 (a1 26030),
// tức đầu ra dừng dưới nguồn khoảng 0,72 V. Ngưỡng cố định trượt khi nguồn đổi 1%, nên so với a1 của cùng khung.
static const int16_t CLIP_HEADROOM = 5950;         // a1 - a0 <= 5950 (0,744 V): cách trần đo được khoảng 170 đơn vị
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

// Một lần chuyển đổi với cấu hình cho trước. false = I2C lỗi hoặc quá thời gian chờ.
bool convert(uint16_t config, uint32_t timeoutUs, int16_t &raw) {
  if (!writeReg(0x01, config)) return false;
  uint32_t t0 = micros();
  uint16_t cfg = 0;
  do {
    if (micros() - t0 > timeoutUs) return false;
    if (!readReg(0x01, cfg)) return false;
  } while ((cfg & 0x8000) == 0);
  uint16_t v;
  if (!readReg(0x00, v)) return false;
  raw = (int16_t)v;
  return true;
}

// Một lần chuyển đổi (~1,2 ms ở 860 SPS). false = I2C lỗi hoặc quá 5 ms.
bool readChannel(uint16_t mux, int16_t &raw) {
  return convert(CFG_BASE | mux, 5000, raw);
}

// Tự kiểm tra ADS1115, để phân biệt "chip đo sai" với "tín hiệu thật sự như vậy". Mỗi dòng:
//   $D,CFG,<ghi>,<đọc lại>            ghi cấu hình không khởi động chuyển đổi; đọc lại phải bằng <ghi> + 32768 (bit rảnh)
//   $D,THR,<lo>,<hi>                  hai thanh ghi ngưỡng, mặc định của chip là 32768 và 32767
//   $D,<kênh>,<pga>,<min>,<max>,<tb>,<chậm>   16 mẫu ở 860 SPS (min, max, trung bình) và 1 mẫu ở 8 SPS
//     kênh: A0, A1 (so với GND), D01 (A0 trừ A1). pga: 0 = ±6,144 V (187,5 µV/đơn vị), 1 = ±4,096 V (125 µV),
//     2 = ±2,048 V (62,5 µV). Chip lành: cùng một kênh ở hai pga phải ra cùng số vôn, và D01 = A0 - A1.
//   $D,ERR,<bước>,0                   I2C lỗi ở bước đó
//   $D,END,0,0
void diagnose() {
  char b[80];
  uint16_t rb = 0, lo = 0, hi = 0;
  const uint16_t idle = 0x4000 | 0x0200 | 0x0100 | 0x00E0 | 0x0003;      // như CFG_BASE|A0 nhưng không có bit khởi động
  if (writeReg(0x01, idle) && readReg(0x01, rb)) { snprintf(b, sizeof(b), "D,CFG,%u,%u", idle, rb); sendFrame(b); }
  else sendFrame("D,ERR,1,0");
  if (readReg(0x02, lo) && readReg(0x03, hi)) { snprintf(b, sizeof(b), "D,THR,%u,%u", lo, hi); sendFrame(b); }
  else sendFrame("D,ERR,2,0");

  static const struct { const char *name; uint16_t mux; uint8_t pga; } T[] = {
    {"A0", 0x4000, 0}, {"A0", 0x4000, 1}, {"A1", 0x5000, 0}, {"A1", 0x5000, 1}, {"D01", 0x0000, 1}, {"D01", 0x0000, 2},
  };
  for (uint8_t i = 0; i < sizeof(T) / sizeof(T[0]); i++) {
    uint16_t base = 0x8000 | T[i].mux | ((uint16_t)T[i].pga << 9) | 0x0100 | 0x0003;
    int16_t v = 0, mn = 32767, mx = -32768, slow = 0;
    long sum = 0;
    bool ok = true;
    for (uint8_t k = 0; k < 16 && ok; k++) {
      ok = convert(base | 0x00E0, 5000, v);
      if (v < mn) mn = v;
      if (v > mx) mx = v;
      sum += v;
    }
    ok = ok && convert(base, 300000, slow);              // 8 SPS: một lần chuyển đổi dài 125 ms
    if (ok) snprintf(b, sizeof(b), "D,%s,%u,%d,%d,%ld,%d", T[i].name, T[i].pga, mn, mx, sum / 16, slow);
    else snprintf(b, sizeof(b), "D,ERR,%u,0", 10 + i);
    sendFrame(b);
  }
  sendFrame("D,END,0,0");
}

bool probeAds() {
  Wire.beginTransmission(ADS_ADDR);
  return Wire.endTransmission() == 0;
}

// Chẩn đoán dây: ai đang trả lời trên bus. Mất vài chục ms, nên chỉ chạy khi được yêu cầu hoặc lúc khởi động lỗi.
void scanI2c() {
  int found = 0;
  for (uint8_t a = 1; a < 127; a++) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) { sendEvent("I2C_FOUND", a); found++; }
  }
  if (!found) sendEvent("I2C_NONE", 0);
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
  else if (cmd[0] == 'i') scanI2c();
  else if (cmd[0] == 'd') diagnose();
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
  if (!adsOk) { sendEvent("ADC_FAIL", 0); scanI2c(); }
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
    if ((int32_t)a1 - (int32_t)a0 <= CLIP_HEADROOM || a0 <= CLIP_LOW) flags |= F_CLIP;
    if (a1 < SUPPLY_MIN || a1 > SUPPLY_MAX) flags |= F_SUPPLY;
  }

  char b[64];
  snprintf(b, sizeof(b), "R,%lu,%lu,%d,%d,%u", (unsigned long)seq++, (unsigned long)millis(), a0, a1, flags);
  sendFrame(b);

  if (millis() - lastHelloMs >= 1000) { lastHelloMs = millis(); sendHello(); }
}
