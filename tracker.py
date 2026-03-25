from flask import Flask, request, render_template_string, jsonify
import simplekml
import time
import math
import threading
import winsound

app = Flask(__name__)
live_data = {}
user_colors = {}

BORDER_START = (33.759406, 78.782919) 
BORDER_END = (33.377942, 78.421278)   
WARNING_DISTANCE_METERS = 500

COLOR_PALETTE = [
    {'hex': '#00FFFF', 'kml': simplekml.Color.cyan},
    {'hex': '#00FF00', 'kml': simplekml.Color.green},
    {'hex': '#FF00FF', 'kml': simplekml.Color.magenta},
    {'hex': '#FFA500', 'kml': simplekml.Color.orange},
    {'hex': '#FFFF00', 'kml': simplekml.Color.yellow},
    {'hex': '#FFFFFF', 'kml': simplekml.Color.white}
]

def distance_to_line_segment(p_lat, p_lon, a_lat, a_lon, b_lat, b_lon):
    meters_per_deg_lat = 111320
    meters_per_deg_lon = 111320 * math.cos(math.radians((a_lat + b_lat) / 2))
    px, py = (p_lon - a_lon) * meters_per_deg_lon, (p_lat - a_lat) * meters_per_deg_lat
    vx, vy = (b_lon - a_lon) * meters_per_deg_lon, (b_lat - a_lat) * meters_per_deg_lat
    line_len_sq = vx*vx + vy*vy
    if line_len_sq == 0: return math.sqrt(px*px + py*py)
    t = max(0, min(1, (px*vx + py*vy) / line_len_sq))
    dx, dy = px - (t * vx), py - (t * vy)
    return math.sqrt(dx*dx + dy*dy)

def sound_laptop_alarm():
    for _ in range(3):
        winsound.Beep(2000, 500)
        time.sleep(0.1)

html_map = """
<!DOCTYPE html>
<html>
<head>
    <title>Tactical Operations Dashboard</title>
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <link rel="stylesheet" href="https://unpkg.com/leaflet/dist/leaflet.css" />
    <script src="https://unpkg.com/leaflet/dist/leaflet.js"></script>
    <style>
        body, html { margin: 0; padding: 0; height: 100%; transition: background-color 0.2s; }
        #map { height: 100vh; width: 100vw; }
        .icon-normal { background: #007bff; border: 2px solid white; border-radius: 50%; width: 15px; height: 15px; }
        .icon-warning { background: #ffcc00; border: 2px solid black; border-radius: 50%; width: 15px; height: 15px; }
        @keyframes pulse { 0% { box-shadow: 0 0 0 0 rgba(255, 0, 0, 0.7); } 70% { box-shadow: 0 0 0 20px rgba(255, 0, 0, 0); } 100% { box-shadow: 0 0 0 0 rgba(255, 0, 0, 0); } }
        .icon-sos { background: red; border: 2px solid white; border-radius: 50%; width: 18px; height: 18px; animation: pulse 1s infinite; }
        @keyframes flash-red { 0%, 100% { filter: hue-rotate(0deg); } 50% { filter: hue-rotate(300deg) saturate(300%); } }
        .alert-mode { animation: flash-red 1s infinite; border: 10px solid red; box-sizing: border-box; }
    </style>
</head>
<body>
    <div id="map"></div>
    <script>
        var map = L.map('map').setView([START_LAT, START_LON], 12);
        L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}').addTo(map);
        var borderCoords = [ [START_LAT, START_LON], [END_LAT, END_LON] ];
        L.polyline(borderCoords, {color: 'red', weight: 4, dashArray: '10, 10'}).addTo(map);

        var userLayers = {};
        function updateMap() {
            fetch('/get_data').then(res => res.json()).then(data => {
                let isAlertActive = false;
                for (var user in data) {
                    let lat = data[user].current.lat;
                    let lon = data[user].current.lon;
                    let batt = data[user].current.batt;
                    let status = data[user].current.status;

                    if (status === 'sos' || status === 'geofence') { isAlertActive = true; }

                    let iconClass = 'icon-normal';
                    if (status === 'low_batt') iconClass = 'icon-warning';
                    if (status === 'sos' || status === 'geofence') iconClass = 'icon-sos';

                    if (userLayers[user]) {
                        userLayers[user].marker.setLatLng([lat, lon]).setIcon(L.divIcon({ className: iconClass }));
                        userLayers[user].marker.setPopupContent(user + " - " + batt + "% Batt"); // UPDATED: Refreshes battery in popup
                        userLayers[user].trail.setLatLngs(data[user].history);
                    } else {
                        let marker = L.marker([lat, lon], {icon: L.divIcon({ className: iconClass })}).addTo(map).bindPopup(user + " - " + batt + "% Batt");
                        let trail = L.polyline(data[user].history, {color: data[user].color, weight: 3, opacity: 0.8, dashArray: '5, 10'}).addTo(map);
                        userLayers[user] = { marker: marker, trail: trail };
                    }
                }
                if (isAlertActive) { document.body.classList.add('alert-mode'); } 
                else { document.body.classList.remove('alert-mode'); }
            });
        }
        setInterval(updateMap, 2000);
    </script>
</body>
</html>
"""

def generate_kml():
    kml = simplekml.Kml(name="Tactical Live Feed")
    lin = kml.newlinestring(name="LAC/LOC Border", coords=[(BORDER_START[1], BORDER_START[0]), (BORDER_END[1], BORDER_END[0])])
    lin.style.linestyle.color = simplekml.Color.red
    lin.style.linestyle.width = 5
    for user, info in live_data.items():
        fol = kml.newfolder(name=user)
        curr = info['current']
        pnt = fol.newpoint(name=f"{user} ({int(curr['batt'])}%)", coords=[(curr['lon'], curr['lat'])])
        if curr['status'] in ['sos', 'geofence']: pnt.style.iconstyle.icon.href = 'http://maps.google.com/mapfiles/kml/paddle/red-stars.png'
        elif curr['status'] == 'low_batt': pnt.style.iconstyle.icon.href = 'http://maps.google.com/mapfiles/kml/paddle/ylw-circle.png'
        else: pnt.style.iconstyle.icon.href = 'http://maps.google.com/mapfiles/kml/paddle/blu-circle.png'
        
        history = info.get('history_export', [])
        if len(history) > 1:
            coords = [(p[1], p[0]) for p in history]
            ls = fol.newlinestring(name="Trail", coords=coords)
            ls.style.linestyle.color = user_colors.get(user, {'kml': 'ffffffff'})['kml']
            ls.style.linestyle.width = 3
    kml.save("live_locations.kml")

@app.route('/location', methods=['GET'])
def update_location():
    user = request.args.get('user')
    lat = float(request.args.get('lat', 0))
    lon = float(request.args.get('lon', 0))
    # DIAGNOSTIC: Check if 'batt' is actually in the URL
    batt_raw = request.args.get('batt')
    batt = float(batt_raw) if (batt_raw and batt_raw != '') else 100.0
    desc = request.args.get('desc', '').upper()
    
    if not user: return "Error", 400

    if user not in live_data:
        live_data[user] = {'history': [], 'current': {}}
        user_colors[user] = COLOR_PALETTE[len(user_colors) % len(COLOR_PALETTE)]

    live_data[user]['history'].append((lat, lon, time.time()))
    live_data[user]['history'] = [p for p in live_data[user]['history'] if time.time() - p[2] <= 3600]
    live_data[user]['history_export'] = [[p[0], p[1]] for p in live_data[user]['history']]

    status = 'normal'
    if batt <= 15: status = 'low_batt'
    if "SOS" in desc: status = 'sos'; threading.Thread(target=sound_laptop_alarm).start()
    if distance_to_line_segment(lat, lon, BORDER_START[0], BORDER_START[1], BORDER_END[0], BORDER_END[1]) <= WARNING_DISTANCE_METERS:
        status = 'geofence'; threading.Thread(target=sound_laptop_alarm).start()

    live_data[user]['current'] = {'lat': lat, 'lon': lon, 'batt': batt, 'status': status}
    
    # NEW: Terminal Printout for Battery Monitoring
    print(f"--- UPDATE: {user} | Battery: {batt}% | Status: {status} ---")
    
    generate_kml()
    return "OK", 200

@app.route('/get_data')
def get_data():
    return jsonify({u: {'current': d['current'], 'history': d['history_export'], 'color': user_colors[u]['hex']} for u, d in live_data.items()})

@app.route('/ipad')
def show_map():
    return render_template_string(html_map.replace("START_LAT", str(BORDER_START[0])).replace("START_LON", str(BORDER_START[1])).replace("END_LAT", str(BORDER_END[0])).replace("END_LON", str(BORDER_END[1])))

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000)