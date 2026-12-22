# HA GroupAlarm API

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg?style=for-the-badge)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/v/release/GamingonTour1/ha-groupalarm-api?style=for-the-badge&color=green)](https://github.com/GamingonTour1/ha-groupalarm-api/releases)
[![GitHub Stars](https://img.shields.io/github/stars/GamingonTour1/ha-groupalarm-api?style=for-the-badge&color=yellow)](https://github.com/GamingonTour1/ha-groupalarm-api/stargazers)
[![License](https://img.shields.io/badge/License-Proprietary-red?style=for-the-badge)](LICENSE)

Eine Home Assistant Integration für die **GroupAlarm API**, um Alarme, Einsätze, Termine und Rückmeldungen direkt in Home Assistant zu integrieren.

--- 
## 🌍 Languages

- 🇩🇪 Deutsch
- 🇬🇧 English (README coming soon...)
- 🇫🇷 Français (README coming soon...)

---

## ⚡ Features

- 🔔 Abruf von aktuellen GroupAlarm Einsätzen (Alarme)
- 📅 Kalender-Integration für Termine (optional aktivierbar)
- 📡 Automatische Aktualisierung via DataUpdateCoordinator (Polling)
- 🧠 Zentrale Verarbeitung aller Organisationsdaten
- 🔁 Binary Sensor für aktiven Alarmstatus
- ✅ Alarme direkt aus Home Assistant zu- oder absagen (Buttons + Aktion)
- 🧾 Vollständige Alarmdetails (Message, Event, Feedback, Resources)
- 👤 Unterstützung mehrerer Organisationen
- ⚙️ Konfiguration via UI (Config Flow + Options Flow)
- ⏱️ Einstellbarer Scan-Intervall (Polling Rate)
- 📆 Einstellbare Termin-Vorschau (Lookahead Days)
- 🚀 HACS kompatibel

---

## ⚙️ Installation

### HACS (empfohlen)

1. HACS → **Integrationen**
2. Menü → **Custom Repository hinzufügen**
3. Repository URL einfügen: https://github.com/GamingonTour1/ha-groupalarm-api
4. Kategorie: **Integration**
5. Integration installieren
6. Home Assistant neu starten

---

## 🔧 Konfiguration

Nach der Installation:

**Einstellungen → Geräte & Dienste → Integration hinzufügen**

Du benötigst:

- 🔑 API Token (GroupAlarm Personal Access Token)
- 🏢 Mitglied einer Organisation in GroupAlarm

1. Lege einen beliebigen Namen fest und füge deinen API Token ein. Falls du deinen Terminkalender von GroupAlarm in Homeassistant integrieren möchtest, dann kannst du ihn unten mit der Checkbox aktivieren.
<p align="center">
  <img src="img/setup.png" width="500"><br>
  <em>Einrichtung Schritt 1</em>
</p>

2. Wähle die Organisationen aus, welche du in GroupAlarm integrieren möchtest
<p align="center">
  <img src="img/setup2.png" width="500"><br>
  <em>Einrichtung Schritt 2</em>
</p>
3. Fertig! :D

---

## ⚙️ Optionen (nachträglich änderbar)

Nach der Einrichtung kannst du die Integration jederzeit über  
**„Gerät → Konfigurieren“** anpassen.

### Verfügbare Optionen:

- 🏢 Organisationen hinzufügen/entfernen
- 📅 Kalender aktivieren/deaktivieren
- ⏱️ Scan Intervall (Polling) ändern
- 📆 Termin-Vorschau (Lookahead Tage) ändern
- 🚀 Zweiter Alarmierungsweg: Intervall in Sekunden (Standard 3, 0 = aus)

<p align="center">
  <img src="img/options.png" width="400"><br>
  <em>Verfügbare Optionen</em>
</p>

⚠️ Änderungen werden automatisch übernommen (kein Neustart notwendig).

---

## 🔑 API-Token in GroupAlarm erstellen

### 1️⃣ GroupAlarm öffnen und anmelden
👉 https://app.groupalarm.com

### 2️⃣ Profil öffnen
Profilbild → **Profil**

<p align="center">
  <img src="img/profile.png" width="500"><br>
  <em>Profil öffnen</em>
</p>

### 3️⃣ API-Schlüssel erstellen
- Tab **Sicherheit**
- API-Schlüssel erstellen

<p align="center">
  <img src="img/api-key.png" width="500"><br>
  <em>API-Schlüssel erstellen</em>
</p>

- Namen vergeben (z. B. Home Assistant)
- Token kopieren

⚠️ Der Token wird nur einmal angezeigt.

---

## 📊 Entitäten

Jede ausgewählte Organisation ist ein eigenes Gerät. Die Entitätsnamen werden in der Sprache von Home Assistant
angezeigt (z. B. „Feuerwehr Rodenberg Letzter Alarm“), die Entitäts-IDs bleiben englisch und ändern sich beim
Update nicht. Intern hängen die Entitäten an der Organisations-ID statt am Namen: Wird eine Organisation in
GroupAlarm umbenannt, entstehen keine neuen Entitäten. Ältere Installationen werden beim ersten Start von 2.4.0
automatisch umgestellt, Bereiche, Labels und Dashboards bleiben erhalten.

### 🧠 Sensor

| Entity                        | Beschreibung |
|-------------------------------|-------------|
| `sensor.ORGNAME_latest_alarm` | Hauptsensor mit Alarmdaten |

**Attribute:**
- message
- event
- creator
- start/endDate
- alarmResources
- optionalContent
- feedback
- selfFeedback

---

### 🔁 Binary Sensor

| Entity                         | Beschreibung |
|--------------------------------|-------------|
| `binary_sensor.ORGNAME_active` | Zeigt ob aktuell ein Alarm aktiv ist |

---

### ✅ Buttons

| Entity                                | Beschreibung |
|---------------------------------------|-------------|
| `button.ORGNAME_accept_alarm`         | Sagt den letzten Alarm zu |
| `button.ORGNAME_decline_alarm`        | Sagt den letzten Alarm ab |

Die Buttons sind nur verfügbar, solange der letzte Alarm aktiv ist und du noch keine Rückmeldung gegeben hast
(GroupAlarm erlaubt keine Änderung einer Rückmeldung).

---

### 📅 Kalender (optional)

| Entity             | Beschreibung |
|--------------------|-------------|
| `calendar.groupalarm_HUBNAME` | Termine aller ausgewählten Organisationen |

---

## ✅ Alarm zu- oder absagen

Rückmeldungen werden im Namen des Token-Inhabers gesendet. GroupAlarm verlangt dafür ein App-Gerät:
verwendet wird das Hauptgerät deines Kontos (die GroupAlarm-App muss also auf mindestens einem Handy eingerichtet sein).

Neben den Buttons gibt es die Aktion `groupalarm.send_alarm_feedback`:

```yaml
action: groupalarm.send_alarm_feedback
data:
  entity_id: sensor.ORGNAME_latest_alarm  # beantwortet den letzten Alarm dieser Organisation
  response: true                          # true = Zusage, false = Absage
  duration: 5                             # optional: Eintreffzeit in Minuten
  distance: 3                             # optional: Entfernung in km
  comment: "Komme direkt zum Gerätehaus"  # optional, max. 100 Zeichen
```

Statt `entity_id` kann auch eine konkrete `alarm_id` angegeben werden.

Mit `response_variable` liefert die Aktion das Ergebnis zurück, statt bei einem Fehler abzubrechen:

```yaml
action: groupalarm.send_alarm_feedback
data:
  entity_id: sensor.ORGNAME_latest_alarm
  response: true
response_variable: rueckmeldung
# rueckmeldung.result: sent | already_answered | alarm_closed | error | no_alarm
# rueckmeldung.success, rueckmeldung.message, rueckmeldung.alarm_id
```

---

## 🚨 Ereignis `groupalarm_new_alarm`

Bei jedem neuen, laufenden Alarm einer ausgewählten Organisation feuert die Integration genau einmal das Ereignis
`groupalarm_new_alarm`. Es eignet sich als Auslöser für Automationen:

```yaml
triggers:
  - trigger: event
    event_type: groupalarm_new_alarm
    event_data:
      organization_id: 12345
```

Daten: `alarm_id`, `organization_id`, `organization_name`, `keyword` (Stichwort), `message`, `what3words`, `alarm_groups`,
`start_date`, `source` (`alarmed` = zweiter Alarmierungsweg, `alarm_list` = normale Abfrage).

Alarme, die beim Start von Home Assistant schon laufen, lösen kein Ereignis aus.

---

## 📍 what3words

Steht im Alarmtext eine what3words-Adresse (z. B. `///tisch.lampe.wald` oder `W3W: tisch.lampe.wald`), liefert der
Latest-Alarm-Sensor sie als Attribut `what3words` und als Link `what3wordsUrl` (`https://w3w.co/…`, öffnet App oder Karte).
Eine Umrechnung in Koordinaten findet nicht statt (dafür wäre ein kostenpflichtiger what3words-API-Schlüssel nötig).

---

## 🚀 Zweiter Alarmierungsweg

Zusätzlich zur normalen Abfrage pro Organisation fragt die Integration mit **einer** Anfrage alle Alarme ab,
in denen du persönlich alarmiert wurdest (`GET /alarms/alarmed`, alle Organisationen). Erkennt dieser Weg einen
neuen Alarm zuerst, feuert er sofort das Ereignis und aktualisiert alle Entitäten. Fehler auf diesem Weg
beeinflussen die Entitäten nicht. Alarme einer Organisation, in denen du nicht alarmiert wurdest, erkennt nur die
normale Abfrage, deshalb laufen beide Wege nebeneinander.

---

## 🩺 Diagnose

Unter **Einstellungen → Geräte & Dienste → GroupAlarm → ⋮ → Diagnose herunterladen** gibt es eine Datei mit dem
Zustand beider Alarmierungswege (ohne Token, ohne Alarmtexte und ohne Daten anderer Mitglieder).

---

## 🔑 Neu anmelden (abgelaufener API-Token)

Lehnt GroupAlarm den API-Token ab (HTTP 401, z. B. weil der Schlüssel gelöscht wurde), hört die Integration auf
abzufragen und Home Assistant zeigt unter **Einstellungen → Geräte & Dienste** „Neu konfigurieren / erneut
authentifizieren“ an. Dort einen neuen Token eintragen; Organisationen, Optionen und Entitäten bleiben erhalten.

Zusätzlich wird einmal das Ereignis `groupalarm_auth_failed` ausgelöst (Daten: `entry_id`, `title`), z. B. für
eine Push-Nachricht:

```yaml
triggers:
  - trigger: event
    event_type: groupalarm_auth_failed
actions:
  - action: notify.mobile_app_mein_iphone
    data:
      title: GroupAlarm
      message: "Login abgelaufen, bitte in Home Assistant neu anmelden"
      data:
        url: /config/integrations/integration/groupalarm
```

---

## ⚙️ Performance & Polling

Die Integration nutzt einen zentralen Coordinator:

- Standard Scan Intervall: **30 Sekunden (konfigurierbar)**
- API Lookahead für Termine: **30 Tage (konfigurierbar)**
- Effiziente Bündelung aller API Requests

---

## 🔐 Sicherheit

API Token wird lokal in Home Assistant gespeichert und nicht extern übertragen.

---

## 📄 License

**Proprietary – All rights reserved.**
