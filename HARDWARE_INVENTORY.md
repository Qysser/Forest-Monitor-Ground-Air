# Hardware inventory and allocation register
Last updated: 2026-12-18
Scope: shared hardware across ForestGuard and related projects. This branch is publicly accessible; do not store credentials or private photos.

## Confirmed inventory from owner photographs and statements
| Asset ID | Component | Qty | Status | Project / installation | Technical notes |
|---|---|---:|---|---|---|
| MCU-001 | ESP32 DevKit USB-C, CH340C | 1 | In use | ForestGuard / ground sensor unit; node ID unconfirmed | Integrated PCB antenna; 3.3 V logic; regulated 5 V USB input |
| MCU-002 | Ai-Thinker ESP32-S module on apparent ESP32-CAM board | 1 | In use | ForestGuard / drone; exact function unconfirmed | Wi-Fi/Bluetooth; antenna configuration and camera connection to verify |
| MCU-003 | ESP-32U development board | 1 | Available (unused); antenna required/verify | Unallocated | External miniature RF connector (U.FL/IPEX-like); use compatible 2.4 GHz antenna before RF transmission; exact connector to verify |
| ACC-001 | ESP32-CAM-MB programmer | 1 | On hand; allocation unconfirmed | — | CH340C, micro USB; not a separate ESP32 |
| SNS-001 | Slotted photoelectric sensor, FC-03-like | 1 | On hand; allocation unconfirmed | — | Optical interruption / encoder; four pins; verify markings and voltage |
| SNS-002 | Infrared obstacle avoidance sensor | 1 | On hand; allocation unconfirmed | — | Exact model unconfirmed; short range; not suitable as primary UAV collision avoidance; possible sheltered docking presence detector |
| ADC-001 | Freenove ADS7830 v2.2 | 1 | On hand; allocation unconfirmed | — | 8-channel 8-bit I2C ADC; verify reference and input voltage limits |
| BJT-001 | NPN transistors | 6 (kit list) | Physical count/model unverified | — | Read part markings before use |
| BJT-002 | PNP transistors | 6 (kit list) | Physical count/model unverified | — | Read part markings before use |

## Candidate / not confirmed owned
| Component | Notes |
|---|---|
| P-channel MOSFET | Listing title NDP6020P conflicts with photographed IRF4905; ownership and quantity not confirmed. Do not treat as stock. Verify low-voltage RDS(on) before reverse-polarity design. |
| 2.4 GHz external antenna | Needed for MCU-003 unless compatible antenna already available; ownership unconfirmed. |

## Previously reported ForestGuard aircraft hardware (reconcile physical stock and current allocation)
| Component | Qty | Last known status / notes |
|---|---:|---|
| MicoAir H743 V2 | 1 | Flight controller; previously USB tested |
| GPS/compass | 1 | Previously wired and lock indicated |
| ELRS XR1 receiver | 1 | Previously bound |
| RadioMaster T8L | 1 | Previously channel-tested |
| 4-in-1 ESC | 1 | Previously powered through smoke stopper; one copper pad reported delaminated; inspect before use |
| Emax ECO II 2306 2400KV | 4 | Motors; current installation to confirm |
| Gemfan WinDancer 5043 propellers | Unknown | Quantity/current condition to confirm |
| Tattu R-Line 4S 1300mAh 150C XT60 | 1 reported | Battery; current condition to confirm |
| ISDT PD60 | 1 reported | Charger; current availability to confirm |
| JHEMCU XT30/XT60 smoke stopper | 1 reported | Bench protection; previously used |

## Maintenance rules
- Read this register before recommending purchases or allocating hardware. Do not assume unlisted items are absent.
- Record new items with unique ID, quantity, exact markings, status, project, physical installation location, technical notes and date.
- Status vocabulary: on hand (allocation unconfirmed), available, reserved, in use, testing, faulty, repair, retired, ordered, unverified.
- When a component is installed, record project/subsystem/location and actual installation date if known; otherwise state date unknown. Split rows or assign individual IDs when quantities have different allocations.
- Never mark an item available, installed, functional or purchased without supporting owner confirmation or evidence.
- Preserve allocation and condition history below; do not delete retired items. Keep project task checklists separate.
- Update this file when the owner reports acquisition, installation, transfer, failure, repair or removal; record dates and evidence. No automatic observation of physical stock.

## Change log
| Date | Change | Evidence |
|---|---|---|
| 2026-12-18 | Initial register; 3 ESP32 units, programmer, sensors, ADC and kit-listed BJTs; prior aircraft hardware listed separately for reconciliation | Owner photos and conversation; exact installation dates not established |
| 2026-12-18 | MCU-001 in ground sensor unit; MCU-002 in drone; MCU-003 unused and unallocated | Owner confirmation; actual installation dates unknown |
