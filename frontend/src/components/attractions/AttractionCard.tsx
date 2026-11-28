import { Attraction } from "@/types";

export function format_attraction_detail(a: Attraction) {
  const lines: string[] = [`📍 **${a.name}**`];
  if (a.district || a.city) lines.push(`🏙️ ${a.city || ""} ${a.district || ""}`.trim());
  if (a.category) lines.push(`🏷️ 類別：${a.category}`);
  if (a.tags?.length) lines.push(`🏷️ 標籤：${a.tags.slice(0, 5).join("、")}`);
  if (a.description) lines.push(`📝 簡介：${a.description.slice(0, 300)}`);
  if (a.address) lines.push(`📮 地址：${a.address}`);
  if (a.phones?.length) lines.push(`📞 電話：${a.phones.join("、")}`);
  if (a.service_time_info) lines.push(`🕒 開放時間：${a.service_time_info}`);
  if (a.is_free === true) lines.push(`💰 費用：免費`);
  else if (a.fee_info) lines.push(`💰 費用：${a.fee_info}`);
  if (a.parking_info) lines.push(`🅿️ 停車：${a.parking_info}`);
  if (a.traffic_info) lines.push(`🚌 交通：${a.traffic_info}`);
  if (a.visit_duration) lines.push(`⏱️ 建議停留：${a.visit_duration}`);
  if (a.website_url) lines.push(`🌐 官網：${a.website_url}`);
  if (a.images?.length) {
    const imgCount = a.images.filter((i) => i.url).length;
    if (imgCount) lines.push(`🖼️ 圖片：${imgCount} 張`);
  }
  return lines.join("\n");
}
