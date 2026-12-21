# Changelog

## 2.7.1

- **Wartungsseite statt Alarmliste:** Eine Antwort ohne gültiges JSON gilt jetzt als Fehler. Bisher sah sie aus wie
  „keine Alarme“, ein laufender Alarm wäre kurz auf „aus“ gesprungen.
- **Alarm-Details nicht ladbar:** Die Entitäten bleiben verfügbar und nutzen die Daten aus der Alarmliste.
- **Schneller:** Organisationen werden gleichzeitig abgefragt. Nach einem neuen Alarm und nach einer Rückmeldung
  aktualisieren sich die Entitäten sofort (vorher bis zu 10 s Verzögerung).
- Mehrere neue Alarme zwischen zwei Abfragen lösen jetzt alle `groupalarm_new_alarm` aus.
- Fehlertexte sind auf 200 Zeichen gekürzt und werden nicht mehr bei jeder Abfrage geloggt; bei Zeitüberschreitung
  steht jetzt ein Grund im Log.
- **Einrichtung:** Ein Konto kann nur noch einmal eingerichtet werden, die Neuanmeldung lehnt den Token eines anderen
  Kontos ab, das Token-Feld ist verdeckt.
- **Optionen** lassen sich auch speichern, wenn GroupAlarm gerade nicht erreichbar ist.
- Kalender: beendete Termine gelten nicht mehr als nächster Termin; bei Anmelde- oder Limit-Fehlern bleiben die
  bisherigen Termine erhalten.

## 2.7.0

- **Schonender zur API:** Bei Fehlern und bei HTTP 429 werden beide Abfragewege langsamer (Pause verdoppelt sich
  bis 60 s, ein `Retry-After` des Servers wird bis 300 s beachtet) und gehen nach dem ersten Erfolg sofort wieder
  auf Normaltempo. Im Normalbetrieb ändert sich nichts.
- Der zweite Alarmweg fragt standardmäßig alle 3 statt 2 Sekunden (20 statt 30 Anfragen pro Minute). Wer den Wert
  in den Optionen gespeichert hat, behält seinen Wert.

## 2.6.0

- **Erreichbarkeit:** Neue Entitäten am Konto: Binärsensor „API erreichbar“ (aus, sobald die letzte Abfrage
  fehlschlug, Attribut `last_error`) und Zeitstempel „Letzte erfolgreiche Abfrage“. Beide bleiben verfügbar,
  auch wenn die API ausfällt.
- **Alarm-Attribute:** `keyword` (Stichwort), `address`, `latitude`, `longitude` am Sensor „Letzter Alarm“, wenn
  GroupAlarm sie liefert (`optionalContent`).

## 2.5.0

- **Reparatur-Hinweis:** Lehnt GroupAlarm den API-Token ab, erscheint in Home Assistant unter Einstellungen > System >
  Reparaturen ein Hinweis (de/en/fr). Er verschwindet von selbst, sobald der Zugang wieder funktioniert.

## 2.4.0

- **Neu anmelden:** Ein abgelehnter API-Token (HTTP 401) startet die Home-Assistant-Neuanmeldung statt endloser
  Fehler. Neues Ereignis `groupalarm_auth_failed` (einmal pro Störung). Der zweite Alarmierungsweg pausiert dabei.
- **Übersetzte Entitätsnamen** (de/en/fr) über `has_entity_name`/`translation_key`; Entitäts-IDs bleiben gleich.
- **Stabile Kennungen:** Unique IDs hängen an der Organisations-ID (`org_<id>_latest_alarm` …) statt am Namen;
  Kalender an der Konfiguration. Automatische Migration (Config-Entry 1.1 → 1.2), Einstellungen bleiben erhalten.
- **Rückmelde-Gerät:** Die Geräte-ID der GroupAlarm-App wird höchstens 1 Stunde gemerkt und nach einem Fehler
  neu geholt (z. B. nach Handywechsel).
- **Aktion `send_alarm_feedback` ohne Entität:** Bei mehreren GroupAlarm-Einträgen wird der genommen, der den
  Alarm kennt, statt einfach der erste.
- Kalender: fehlerhafte Termine werden übersprungen statt die ganze Liste abzubrechen.
- Prüfungen im Repo: ruff und pytest als GitHub Action, `ruff.toml`, Testabhängigkeit fest versioniert.

## 2.3.1

- what3words-Adressen im Alarmtext erkennen (Attribute `what3words`, `what3wordsUrl`, Ereignisfeld).

## 2.3.0

- Zweiter Alarmierungsweg (`/alarms/alarmed`), Ereignis `groupalarm_new_alarm`, Rückgabewert der Rückmelde-Aktion,
  Diagnose.

## 2.2.2

- Fehlerbehebungen: Alarmstatus aus der Alarmliste, keine Gerätelöschung beim Neuladen, Timeouts.
