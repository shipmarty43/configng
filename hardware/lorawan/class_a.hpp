// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "node.hpp"
#include <iostream>

namespace lw {
inline Snapshot loadSession(Node& node, const Config& config, Store& store) {
    auto state = store.load(config.identity);
    node.restore(state);
    return state;
}

// Waveshare's external switch is HIGH for RX, LOW for TX and idle.
inline void configureSwitch(Module& module) { module.setRfSwitchPins(31, RADIOLIB_NC); }

// The clock returns wall seconds for durable backoff. The slot waiter returns
// false on shutdown. RadioLib uses the PHY's own clock for Class A windows.
template<class Clock, class Wait>
void runClassA(SX1262& radio, Module& module, Node& node, const Config& c,
               Store& store, Snapshot& state, Clock now, Wait waitForSlot) {
    radio.tcxoVoltage = 0; // The Waveshare board has a crystal.
    ConfigLoRa_t rf;
    rf.frequency = 433.175;
    rf.power = 10;
    require(radio.begin(rf) == RADIOLIB_ERR_NONE, "SX1262 initialization failed");
    struct Standby {
        SX1262& radio;
        ~Standby() { try { radio.standby(); } catch (...) {} }
    } cleanup{radio};
    require(radio.setDio2AsRfSwitch(true) == RADIOLIB_ERR_NONE, "DIO2 RF switch failed");
    configureSwitch(module);

    node.setDutyCycle(true); node.setADR(true);
    if(node.pending()) {
        lw::require(node.activateOTAA()==RADIOLIB_LORAWAN_SESSION_RESTORED,"Session resume failed");
        std::cout<<"session_restored\n"<<std::flush;
    }
    while (waitForSlot(state.readyAt)) {
        // Durable write-ahead barrier. No previous session survives a crash
        // during RF exchange. A join also reserves its nonce before any TX.
        state.session.clear(); state.readyAt=now()+3600;
        int result=0;
        node.rejoinIfCounterExhausted();
        if(!node.isActivated()) {
            auto floor=static_cast<uint16_t>(node.nextNonce()+1);
            state.nonces=node.reserveJoin(); store.save(state);
            result=node.activateOTAA();
            node.commitNonceFloor(floor);
            std::cout<<"join_result="<<result<<"\n"<<std::flush;
        } else {
            state.nonces=node.nonces(); store.save(state);
            std::array<uint8_t,RADIOLIB_LORAWAN_MAX_PAYLOAD_SIZE+1> down{}; size_t count=0;
            LoRaWANEvent_t upEvent{},downEvent{};
            result=node.sendReceive(c.payload.data(),c.payload.size(),c.port,down.data(),&count,c.confirmed,&upEvent,&downEvent);
            lw::require(count<=down.size(),"Downlink exceeded receive buffer");
            std::cout<<"uplink_result="<<result<<" ack="<<downEvent.confirming<<" downlink_bytes="<<count;
            if(result>0) std::cout<<" downlink_port="<<unsigned(downEvent.fPort)<<" downlink_hex="<<lw::hex(lw::Bytes(down.begin(),down.begin()+count));
            std::cout<<"\n"<<std::flush;
        }
        bool success=result>=0 || result==RADIOLIB_LORAWAN_NEW_SESSION || result==RADIOLIB_LORAWAN_SESSION_RESTORED;
        // A failed transmit can be ambiguous; never retry an old frame
        // counter in that session, even without a process restart.
        if(!success) node.clearSession();
        state.nonces=node.nonces();
        if(node.isActivated() && success) state.session=node.session();
        state.readyAt=now()+(success?std::max<uint64_t>(c.interval,(node.timeUntilUplink()+999)/1000):3600);
        store.save(state);
    }
}
}
