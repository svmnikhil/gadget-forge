// The LED on D9 lights when the knob on A0 is past halfway.
const int KNOB = A0;
const int LED = 9;
void setup() { pinMode(LED, OUTPUT); digitalWrite(LED, LOW); }
void loop() { digitalWrite(LED, analogRead(KNOB) > 512 ? HIGH : LOW); delay(5); }
