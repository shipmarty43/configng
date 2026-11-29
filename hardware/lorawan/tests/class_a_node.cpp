// SPDX-License-Identifier: GPL-3.0-or-later
#include "class_a.hpp"

// Test-only HAL. SPI and DIO1 terminate at the parent process. No WiringPi,
// spidev, sockets or device nodes are used by this executable.
class PipeHal : public RadioLibHal {
    uint64_t us = 1000000, irqAt = 0;
    bool rxSwitch = false, notified = false;
    void (*onDio)() = nullptr;

    void advance(uint64_t delta) {
        us += delta;
        if (onDio && irqAt && us >= irqAt && !notified) {
            notified = true;
            onDio();
        }
    }
public:
    PipeHal() : RadioLibHal(0,1,0,1,1,2) {}
    uint64_t wall() const { return 1800000000ULL + us / 1000000; }
    void waitUntil(uint64_t t) { if (t > wall()) advance((t-wall())*1000000); }
    void pinMode(uint32_t, uint32_t) override {}
    void digitalWrite(uint32_t pin, uint32_t value) override {
        if (pin == 31) rxSwitch = value;
        else lw::require(pin == 12 || pin == RADIOLIB_NC, "Unexpected GPIO write");
    }
    uint32_t digitalRead(uint32_t pin) override {
        if (pin == 36) return irqAt && us >= irqAt;
        lw::require(pin == 38 || pin == RADIOLIB_NC, "Unexpected GPIO read");
        return 0;
    }
    void attachInterrupt(uint32_t pin, void (*cb)(), uint32_t) override {
        lw::require(pin == 36, "Unexpected interrupt");
        onDio = cb;
        notified = false;
    }
    void detachInterrupt(uint32_t pin) override { lw::require(pin == 36, "Unexpected interrupt"); onDio = nullptr; }
    void yield() override { advance(100); }
    void delay(RadioLibTime_t ms) override { advance(uint64_t(ms)*1000); }
    void delayMicroseconds(RadioLibTime_t delta) override { advance(delta); }
    RadioLibTime_t millis() override { return us / 1000; }
    RadioLibTime_t micros() override { return us; }
    long pulseIn(uint32_t, uint32_t, RadioLibTime_t) override { throw std::logic_error("unexpected pulseIn"); }
    void spiBegin() override {}
    void spiEnd() override {}
    void spiBeginTransaction() override {}
    void spiEndTransaction() override {}
    void spiTransfer(uint8_t* out, size_t n, uint8_t* in) override {
        std::cout << "SPI " << us << ' ' << rxSwitch << ' ' << lw::hex({out,out+n}) << std::endl;
        std::string reply;
        uint64_t due;
        lw::require(bool(std::cin >> due >> reply), "SPI twin disconnected");
        const auto data = lw::unhex(reply);
        lw::require(data.size() == n, "Bad SPI twin length");
        std::copy(data.begin(),data.end(),in);
        if (due != irqAt) notified = false;
        irqAt = due;
        advance(5);  // register polling also advances virtual time
    }
};

int main(int argc, char** argv) {
    try {
        lw::require(argc == 5, "Expected config, credentials, state directory and exchange count");
        const auto config = lw::loadConfig(argv[1],argv[2]);
        lw::Store store(argv[3]);
        PipeHal hal;
        Module module(&hal,RADIOLIB_NC,36,12,38);
        SX1262 radio(&module);
        lw::Node node(&radio);
        node.credentials(config);
        auto state = lw::loadSession(node, config, store);
        hal.waitUntil(state.readyAt);
        auto remaining = lw::number(argv[4],1,10);
        lw::runClassA(radio,module,node,config,store,state,[&]{return hal.wall();},[&](uint64_t deadline) {
            // At this boundary the preceding session snapshot was committed.
            std::cout << "STATE " << node.isActivated() << ' ' << node.getDevAddr()
                      << ' ' << node.getFCntUp() << ' ' << node.getNFCntDown()
                      << ' ' << node.getAFCntDown() << ' ' << node.nextNonce() << std::endl;
            if (!remaining) return false;
            --remaining;
            hal.waitUntil(deadline);
            return true;
        });
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "Class A test node: " << e.what() << '\n';
        return 1;
    }
}
