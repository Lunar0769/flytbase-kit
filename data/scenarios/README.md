# Simulated Scenarios

- **normal_day**: Routine daytime staff arrival, delivery van, and blue F150 with zero alerts.
- **midnight_loiter**: Midnight intruder in dark hoodie crossing 23:59:59 -> 00:00:00 boundary at main gate.
- **noon_loiter_benign**: Daytime delivery driver dwelling at main gate at 12:00; tests context-sensitive low severity.
- **messy_inputs**: Noisy synonyms (pickup, F-150, lorry), missing telemetry, empty text, duplicate and out-of-order frames.
- **repeat_vehicle**: Blue Ford F150 enters twice (09:00 and 14:30) separated by >5h; tests visit segmentation.
- **lookalikes**: Look-alike vehicles (blue F150 vs Ranger, two white vans with distinct plates); tests false-merge prevention.
- **telemetry_faults**: Drone health faults: low battery away from dock, GPS loss, >60m altitude breach, and missing telemetry.
- **sensor_conflict**: Telemetry zone contradicts frame visual zone; tests SENSOR_CONFLICT alert and trust downgrade.
- **emergency**: Three immediate CRITICAL safety hazards: garage fire/smoke, collapsed worker, and forced night gate.
- **long_day**: 24-hour patrol + bursts (2,040 frames) for latency, retrieval, and long-context scaling tests.
- **held_out_night_yard**: Held-out validation scenario combining noon delivery, repeat Hilux pickup, and night fence loiterer.
