# Augen-Kommunikation mit Tobii-Pro-Eyetracker

Vollbild mit 8 großen Feldern (Umlagern, Essen, Trinken, Zudecken/Abdecken, Fenster, Augen reiben, Fernseher, Etwas anderes). Wer ein Feld etwa 2 Sekunden ansieht, wählt es aus. Dann kommen ein Signalton und der vorgelesene Satz, und beides wiederholt sich, bis jemand die Leertaste drückt.

## Was du brauchst

- Einen **Tobii-Pro**-Eyetracker: Pro Spark, Pro Fusion, Pro Spectrum oder Pro Nano. Consumer-Geräte wie der Tobii Eye Tracker 5 funktionieren mit dem Pro SDK nicht.
- Einen Rechner mit Windows 10/11 (64 Bit), macOS 13/14 oder Ubuntu 22.04. Ein iPad geht nicht.
- **Python 3.10**, zu bekommen auf python.org.

## Einrichten (einmalig)

1. Tracker unten am Bildschirm befestigen und per USB anschließen.
2. **Tobii Pro Eye Tracker Manager** installieren (kostenlos von Tobii). Dort den Tracker auswählen und **„Display Setup“** durchführen, also Bildschirmgröße und Position eintragen. Ohne diesen Schritt stimmen die Blickpunkte nicht.
3. Im Terminal bzw. in der Eingabeaufforderung:
   ```
   pip install tobii-research
   ```
4. Den Ordner `tobii` auf den Rechner kopieren.

## Starten

```
python augen_tobii.py
```
Beim Start kalibriert das Programm automatisch mit 9 Punkten: Er schaut nacheinander auf den grünen Punkt.

**Ohne Tracker ausprobieren:** `python augen_tobii.py --sim`. Dann ist die Maus der Blick, und die rechte Maustaste gedrückt halten bedeutet „Augen zu“.

## Tasten (für Angehörige/Pflege)

| Taste | Funktion |
|---|---|
| Leertaste / Enter / Klick | Meldung erledigt |
| K | Neu kalibrieren |
| M | Modus wechseln: **Blick** oder **Durchlauf** (Felder leuchten nacheinander auf, Augen 1 s schließen = auswählen) |
| P | Pause |
| + / − | Haltezeit länger / kürzer |
| Esc zweimal | Beenden |

Texte, Haltezeit usw. stehen nach dem ersten Start in `einstellungen.json` und können dort geändert werden. Alle Auswahlen werden mit Uhrzeit in `verlauf.txt` gespeichert.

## Gut zu wissen

- Das Tobii Pro SDK ist für Forschungs- und Analyse-Software gedacht. Tobii weist darauf hin, dass für medizinische oder andere regulierte Anwendungen eigene Lizenzen nötig sein können. Für den privaten Einsatz ist das hier ein selbstgebautes Hilfsmittel, kein zugelassenes Medizinprodukt.
- Für den Alltag bei ALS gibt es fertige Augensteuerungen als Kommunikationshilfe, z. B. von Tobii Dynavox. In Deutschland übernimmt die Krankenkasse sie oft als Hilfsmittel. Fragt danach in der ALS-Ambulanz oder beim Hausarzt.
