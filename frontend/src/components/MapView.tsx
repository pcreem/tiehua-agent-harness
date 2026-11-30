"use client";

import { useEffect } from "react";
import { MapContainer, Marker, Popup, TileLayer, useMap } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import { Attraction } from "@/types";

interface MapViewProps {
  attractions: Attraction[];
  height?: string;
}

// 子元件：地圖就緒後取得 map 實例並 fit bounds
function MapFitBounds({ attractions }: { attractions: Attraction[] }) {
  const map = useMap();
  useEffect(() => {
    if (!map || attractions.length === 0) return;
    const L = (window as any).L;
    const group = new L.featureGroup(
      attractions.map((a) => new L.marker([a.latitude!, a.longitude!]))
    );
    map.fitBounds(group.getBounds().pad(0.15));
  }, [map, attractions]);
  return null;
}

export default function MapView({ attractions, height = "400px" }: MapViewProps) {
  const visible = attractions.filter((a) => a.latitude != null && a.longitude != null);

  if (visible.length === 0) return null;

  return (
    <div style={{ height, width: "100%", borderRadius: "8px", border: "1px solid #DCE3DD" }}>
      <MapContainer center={[23.7, 121.0]} zoom={7} style={{ height: "100%", width: "100%" }}>
        <TileLayer
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        />
        <MapFitBounds attractions={visible} />
        {visible.map((a) => (
          <Marker key={a.id} position={[a.latitude!, a.longitude!]}>
            <Popup>
              <div className="text-sm">
                <div className="font-bold text-[#27332F]">{a.name}</div>
                {a.city || a.district && <div className="text-xs text-[#6B7280]">{a.city} {a.district}</div>}
              </div>
            </Popup>
          </Marker>
        ))}
      </MapContainer>
    </div>
  );
}
