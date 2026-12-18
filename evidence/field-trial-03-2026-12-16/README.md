# Forest Guard — field trial 03 (16 December 2026)

> **18 December update:** [Onboard DataFlash validation](onboard-dataflash/README.md) independently confirms both landings and provides measured flight metrics. Earlier statements about missing onboard evidence are retained as historical context.

> **Digital evidence update:** [Database audit and quantitative results](digital-evidence/README.md) now supplement the original operator report and image previews.

**Operator:** Abdul Mohaimen Raad · **Location:** outdoor stadium · **Record type:** field experiment archive.

The operator reported **two completed autonomous sorties**: departure, travel toward the selected observation area, a hold/orbit, return and landing. A powered ESP32-CAM held photographs temporarily in PSRAM, and the operator later imported photos manually to the laptop. The attached images show aerial views of the stadium and nearby ground. “Trial 03” is the provisional name used for this record; the numbering of earlier trials has not been independently reconciled.

This archive describes the system, the sequence reported and the evidence supplied. It distinguishes direct observations from inferences. The ten initial uploads and twelve later numbered images are **chat-produced WebP previews**, not the original ESP32-CAM JPEG files. A preview has no verified capture time, GPS coordinates or assignment to one of the two sorties.

## Purpose and experimental configuration

Forest Guard is an academic ground–air monitoring prototype. A registered ground event can trigger an ArduPilot inspection mission to a selected location, while an onboard camera provides images for subsequent review. The S1 ground sensor used in the project is a **PIR motion detector**, not a fire or smoke sensor. This stadium experiment assessed the physical inspection/return sequence and whether photographs could be recovered after camera Wi-Fi interruption. It did not test wildfire detection accuracy.

The [preserved original field-trial code on `main`](https://github.com/Qysser/Forest-Monitor-Ground-Air) and the [later integrated desktop 1.4.5 candidate](https://github.com/Qysser/Forest-Monitor-Ground-Air/blob/integration/forest-guard-desktop/desktop/distribution/README.md) are separate code lines. The integrated candidate documents a one-alert S1 mission containing takeoff, optional hold, six local inspection points and RTL, plus a separate camera timer. The exact build, settings and onboard mission used during each reported sortie are not established by the material in this archive.

### Configuration map

```mermaid
flowchart TD
    S["Registered S1 · PIR motion input"] --> D["Desktop · event and mission interface"]
    D --> F["Autopilot · S1 inspection and RTL"]
    D --> C["ESP32-CAM · independent timer"]
    C --> P["Temporary JPEG buffer · PSRAM"]
    F --> L["Return and landing · operator observed"]
    P --> M["Photo import · manually requested"]
    M --> V["Laptop photo review"]
```

The map identifies components and the documented workflow. It is not a timestamp-verified causal trace of either sortie. The camera has no direct flight-controller arrival input; camera Wi-Fi and aircraft telemetry use different links.

## Sequence and evidence

1. **SD-card interface:** Prior SD-only tests on the AI Thinker ESP32-CAM failed to mount the card in both SD_MMC and SPI modes. SDMMC reported `sdmmc_init_ocr: send_op_cond (1) returned 0x107`. The card was readable on a computer. This identifies a board-side/interface problem in that test, without establishing the exact cause or proving that the card itself is faulty.
2. **Temporary image storage:** The separate [PSRAM camera experiment](https://github.com/Qysser/Side-Projects/tree/main/ForestGuard-Camera-PSRAM) buffered JPEGs while the camera remained powered. A bench log reported 4,194,304 bytes of PSRAM and a 2,282,728-byte image-storage budget. Earlier high-resolution bench images were about 139–152 KB. These measurements do not identify the size of original photographs from the stadium.
3. **A separate aborted attempt:** Before the completed sorties reported here, an attempted mission stopped before arming because the camera timer returned HTTP 409 Conflict. The exact active camera state behind that response was not established. The refusal must not be interpreted as a failed flight of either completed sortie.
4. **Outdoor flights:** The operator observed two takeoff–inspection–return–landing sequences at the stadium. The hold/orbit provided changing viewpoints but felt longer than intended. Both landings appeared displaced from the takeoff point. Aircraft-to-laptop telemetry was lost intermittently, and the interface displayed a lost-heartbeat/unknown-outcome message during the field activity. No onboard log is attached here to measure the link gaps, flight path or landing displacement.
5. **Photos after return:** The operator manually requested an import and supplied ten initial previews plus twelve numbered camera previews, `FG_0000`–`FG_0011`. The images depict stadium seating, field, running track, surroundings and ground, including aerial viewpoints. The two preview sets may overlap; they do not establish 22 distinct original captures. Nor do the available files establish exactly when, where, or on which sortie each original frame was taken.

## Observed results

| Aspect | Result in this record | Interpretation limit |
| --- | --- | --- |
| Aircraft flight | Two completed inspection-and-return sorties reported by the operator. | The archive lacks both onboard logs and a verified point-by-point track. |
| Inspection movement | Hold/orbit worked visibly and appeared long. | Exact dwell time, route and energy cost were not measured here. |
| Return and landing | Return and landing observed; offset from launch noticed twice. | Displacement and causes cannot be quantified from the previews. |
| Camera output | Ten first previews and twelve later numbered previews shared. | WebP derivatives may overlap and are not original JPEG evidence of resolution or capture time. |
| Camera-to-laptop transfer | Manual import after return provided photographs. | Automatic postflight import was not established in the observed sequence. |
| Ground telemetry | Intermittent laptop connection loss reported. | A laptop heartbeat gap does not by itself establish an onboard flight outcome. |
| Wildfire assessment | No fire or smoke-labelled test performed. | The images do not establish detection accuracy or a fire alert. |

## Technical interpretation of the observations

**Photo count and capacity.** Desktop 1.4.5 documents a 120-second default capture period and a 10-second interval, producing up to twelve attempts. That setting is consistent with the number of named previews, but the original timer state, attempt log and JPEG sizes were not preserved in this archive. Bench images of roughly 139–152 KB suggest that about fifteen images of that size could occupy the logged 2,282,728-byte image budget; actual flight-frame size and free memory may differ. The previews do not show that the PSRAM was full. A camera reset or loss of power before transfer erases its untransferred PSRAM images.

**Image clarity.** The camera firmware's setup sequence forces QVGA after initialization. This explains why a resolution adjusted temporarily can return to a small setting after power cycling. The twelve numbered chat previews are 320 × 240 WebP derivatives, so their apparent blur or size cannot quantify the original JPEG resolution. Exposure, motion, vibration and lens orientation cannot be isolated from the material available here.

**Connection and landing.** The desktop implementation treats a MAVLink heartbeat gap exceeding five seconds as link loss and closes its session. The observed field disconnects could involve radio, USB/COM, power or application behaviour; this record does not discriminate among them. Likewise, an offset landing could relate to HOME position, GPS/compass state, RTL configuration or other conditions; no cause is assigned without onboard data. The observed return and landing are operator reports independent of the laptop's temporary unknown state.

**Transfer.** Manual photo import worked sufficiently for the operator to provide previews. The automatic sync path was not observed completing without intervention. This distinction matters because the camera's archive is volatile while the aircraft is away from Wi-Fi.

## Supplied image gallery

### First ten previews

The numerical names are chat attachment names, **not a verified chronology**:

![Initial chat preview 63748](./63748.webp)

![Initial chat preview 63749](./63749.webp)

![Initial chat preview 63750](./63750.webp)

![Initial chat preview 63751](./63751.webp)

![Initial chat preview 63752](./63752.webp)

![Initial chat preview 63753](./63753.webp)

![Initial chat preview 63754](./63754.webp)

![Initial chat preview 63755](./63755.webp)

![Initial chat preview 63756](./63756.webp)

![Initial chat preview 63757](./63757.webp)

### Twelve numbered camera previews

These filenames reflect the camera IDs as supplied through chat. Each displayed WebP is a preview, not the original ESP32-CAM JPEG:

![Numbered camera preview FG_0000](./named-photo-previews/FG_0000.webp)

![Numbered camera preview FG_0001](./named-photo-previews/FG_0001.webp)

![Numbered camera preview FG_0002](./named-photo-previews/FG_0002.webp)

![Numbered camera preview FG_0003](./named-photo-previews/FG_0003.webp)

![Numbered camera preview FG_0004](./named-photo-previews/FG_0004.webp)

![Numbered camera preview FG_0005](./named-photo-previews/FG_0005.webp)

![Numbered camera preview FG_0006](./named-photo-previews/FG_0006.webp)

![Numbered camera preview FG_0007](./named-photo-previews/FG_0007.webp)

![Numbered camera preview FG_0008](./named-photo-previews/FG_0008.webp)

![Numbered camera preview FG_0009](./named-photo-previews/FG_0009.webp)

![Numbered camera preview FG_0010](./named-photo-previews/FG_0010.webp)

![Numbered camera preview FG_0011](./named-photo-previews/FG_0011.webp)

## Source context

- [Archived field-trial summary, issue #5](https://github.com/Qysser/Forest-Monitor-Ground-Air/issues/5)
- [Integrated desktop release description](https://github.com/Qysser/Forest-Monitor-Ground-Air/blob/integration/forest-guard-desktop/desktop/distribution/README.md)
- [PSRAM contingency project](https://github.com/Qysser/Side-Projects/tree/main/ForestGuard-Camera-PSRAM)
