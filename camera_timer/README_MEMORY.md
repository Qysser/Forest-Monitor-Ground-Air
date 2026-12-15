# Camera memory alternative — experimental

`Camera_Timer_Memory/Camera_Timer_Memory.ino` uses the AI Thinker ESP32-CAM OV2640 and **PSRAM** instead of the failed microSD interface. PSRAM is volatile: an ESP32 reset, power loss, or a battery disconnect destroys every unsynchronized image. This is a bench candidate, not validated flight firmware. The original working field trial remains separate.

The sketch allocates at most 100 JPEG copies in PSRAM, leaving at least 1 MiB or one third of the initially free PSRAM (whichever is larger) for camera and Wi-Fi. It stops capturing when this bound is reached and prints a specific reason. It also prints actual detected flash, total PSRAM, free PSRAM, and archive capacity at boot. The actual photo count depends on JPEG sizes and lighting. It does not write to SPI flash and does not use a custom partition table. The camera must remain powered from capture through Wi-Fi synchronization.

Bench sequence:

1. Keep a recoverable copy of the previous camera sketch. Select **AI Thinker ESP32-CAM** in Arduino IDE; open `Camera_Timer_Memory.ino` from its own folder. Configure Wi-Fi and a private camera key locally; do not commit them.
2. Upload, release IO0, and reboot. At 115200 baud inspect `FG_MEMORY` for nonzero PSRAM and `image_capacity`. `S` buffers one image; it does not require an SD card. Verify `FG_TEST: buffered FG_0000.jpg ...`.
3. Keep the ESP32 powered. With the laptop on the same network, use the app's camera key and **Sync camera photos** or query port 82 with the key. `GET /storage` is `PSRAM_VOLATILE`; `/files` lists images and `/photo?name=FG_0000.jpg` returns JPEG bytes. The laptop validates and atomically saves each image before sending `POST /ack?name=...` to free camera memory.
4. Only after all images are on the laptop, disconnect power. Repeat for several photos before evaluating the timer or flight integration.

The `/arm` timer is still started near AUTO activation and has no physical connection to the flight controller or exact knowledge of arrival at S1. It can exhaust PSRAM before the drone reaches S1; do not use it to claim coverage of S1 until the measured photo size, available capacity, and flight timing are verified. No offline video is stored. The app keeps its existing `captures/camera_sd` destination to avoid disrupting existing saved photos; it distinguishes the volatile firmware with `/storage` and acknowledges only its images.

The currently supplied `Camera_Timer_SD/partitions.csv` is unrelated to this alternative. It defines a 128 KiB raw `fr` partition and no LittleFS filesystem; simply replacing SD writes with flash filesystem calls would not provide useful persistent storage. Repartitioning internal flash is a separate choice, requiring confirmation of the camera's physical flash capacity and preservation of any existing data.
