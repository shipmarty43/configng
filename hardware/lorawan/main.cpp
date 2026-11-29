// SPDX-License-Identifier: GPL-3.0-or-later
#include "hal.hpp"
#include "radio_lock.hpp"
#include <optional>
#include "class_a.hpp"
#include <iostream>
#include <ctime>

namespace {
uint64_t now() {
    auto n=time(nullptr);
    lw::require(n>=1767225600,"Set a trustworthy system clock before radio operations");
    return n;
}
void waitUntil(uint64_t t) {
    while(!lw::stopping && now()<t) std::this_thread::sleep_for(std::chrono::seconds(1));
}
}
int main(int argc,char** argv) {
    try {
        if(argc==2 && std::string(argv[1])=="--version") {
            std::cout<<"opi-lorawan 0.1; RadioLib "<<lw::revision<<"; EU433 OTAA-1.0.4 Class A\n"; return 0;
        }
        lw::require(argc==5,"Usage: opi-lorawan check|preflight|status|provision|run CONFIG CREDENTIALS STATE_DIRECTORY");
        const std::string action=argv[1];
        lw::require(action=="check" || action=="preflight" || action=="status" || action=="provision" || action=="run","Unknown action");
        auto c=lw::loadConfig(argv[2],argv[3]);
        if(action=="check" || action=="preflight") {
            if(action=="preflight") lw::require(c.enabled && c.verified,"LoRaWAN is disabled or wiring is not verified");
            std::cout<<"Configuration valid: EU433 Class A OTAA-1.0.4; enabled="<<c.enabled
                     <<" wiring_verified="<<c.verified<<"; hardware not probed\n"; return 0;
        }
        lw::Store store(argv[4]);
        // Constructing the HAL/module/node does not open any hardware.
        std::optional<lw::RadioLock> owner; // Release after HAL cleanup.
        lw::Hal hal(c.spi); Module module(&hal,RADIOLIB_NC,36,12,38); SX1262 radio(&module); lw::Node node(&radio);
        node.credentials(c);
        if(action=="status") {
            auto s=lw::loadSession(node,c,store);
            std::cout<<"State valid; saved_session="<<!s.session.empty()<<" next_operation_not_before="<<s.readyAt
                     <<"; connectivity not probed\n"; return 0;
        }
        if(action=="provision") {
            lw::require(!store.exists(),"State already exists; refusing to reset identity/counters");
            store.save({c.identity,node.nonces(),{},0});
            std::cout<<"Fresh identity state provisioned; no hardware accessed\n"; return 0;
        }
        lw::require(c.enabled && c.verified,"Enable only after verifying HAT revision, SPI route, kernel CS and RF switch");
        auto state=lw::loadSession(node,c,store);
        owner.emplace();
        signal(SIGINT,[](int){lw::stopping=1;}); signal(SIGTERM,[](int){lw::stopping=1;});
        waitUntil(state.readyAt); if(lw::stopping) return 0;
        lw::runClassA(radio,module,node,c,store,state,now,[](uint64_t deadline) {
            waitUntil(deadline);
            return !lw::stopping;
        });
        return 0;
    } catch(const std::exception& e) {
        std::cerr<<"opi-lorawan: "<<e.what()<<"\n"; return 1;
    }
}
