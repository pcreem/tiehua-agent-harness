import { useEffect, useRef, useCallback } from "react";
import { MapContainer, TileLayer, Marker, Popup, Polyline } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import { Attraction } from "@/types";
import { cn } from "@/lib/utils";

interface AttractionMapProps {
  attractions: Attraction[];
  onAttractionClick?: (attraction: Attraction) => void;
  height?: string;
  className?: string;
  route?: Attraction[];
}

const DEFAULT_CENTER: [number, number] = [23.7, 121.0];
const DEFAULT_ZOOM = 7;

interface AttractionWithDist extends Attraction {
  _dist: number;
}

export function AttractionMap({
  attractions,
  onAttractionClick,
  height = "500px",
  className = "",
  route,
}: AttractionMapProps) {
  const mapRef = useRef<any>(null);

  const markersWithCoords = attractions.filter(
    (a) => a.latitude != null && a.longitude != null
  );

  const fitBounds = useCallback(() => {
    if (!mapRef.current || markersWithCoords.length === 0) return;
    const L = (window as any).L;
    const group = new L.featureGroup(
      markersWithCoords.map((a) => new L.marker([a.latitude!, a.longitude!]))
    );
    mapRef.current.fitBounds(group.getBounds().pad(0.15));
  }, [markersWithCoords]);

  useEffect(() => {
    fitBounds();
  }, [fitBounds, markersWithCoords.length]);

  const onMapClick = useCallback(
    (e: any) => {
      const { lat, lng } = e.latlng;
      const closest = markersWithCoords.reduce<AttractionWithDist | null>((best, a) => {
        if (!a.latitude || !a.longitude) return best;
        const d = Math.hypot(a.latitude - lat, a.longitude - lng);
        if (!best || d < best._dist) return { ...a, _dist: d };
        return best;
      }, null as AttractionWithDist | null);
      if (closest && onAttractionClick) {
        const { _dist, ...rest } = closest;
        onAttractionClick(rest);
      }
    },
    [markersWithCoords, onAttractionClick]
  );

  return (
    <div className={cn("w-full h-full rounded-xl border border-[#DCE3DD]", className)} style={{ height }}>
      <MapContainer
        center={DEFAULT_CENTER}
        zoom={DEFAULT_ZOOM}
        style={{ height: "100%", width: "100%" }}
        whenReady={((map: any) => {
          mapRef.current = map;
          map.on("click", onMapClick);
        }) as any}
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        {markersWithCoords.map((a) => (
          <Marker
            key={a.id || a.name}
            position={[a.latitude!, a.longitude!] as [number, number]}
            eventHandlers={{
              click: () => {
                if (onAttractionClick) onAttractionClick(a);
                mapRef.current?.flyTo([a.latitude!, a.longitude!] as [number, number], 14);
              },
            }}
          >
            <Popup>
              <div className="p-2">
                <div className="font-semibold text-[#27332F]">{a.name}</div>
                {a.district && (
                  <div className="text-xs text-[#6B7280]">{a.city} {a.district}</div>
                )}
                {a.category && (
                  <div className="text-xs text-[#0ea5e9] font-medium mt-1">{a.category}</div>
                )}
              </div>
            </Popup>
          </Marker>
        ))}
        {route && route.length > 1 && (
          <Polyline
            positions={route
              .filter((a) => a.latitude != null && a.longitude != null)
              .map((a) => [a.latitude!, a.longitude!] as [number, number])}
            color="#0ea5e9"
            weight={3}
            opacity={0.7}
            dashArray="6, 6"
          />
        )}
      </MapContainer>
    </div>
  );
}
