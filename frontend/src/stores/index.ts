import { create } from "zustand";
import { persist, createJSONStorage } from "zustand/middleware";
import { Attraction } from "@/types";

interface FavoritesState {
  favorites: Attraction[];
  addFavorite: (attraction: Attraction) => void;
  removeFavorite: (id: string) => void;
  toggleFavorite: (attraction: Attraction) => void;
  isFavorited: (id: string) => boolean;
  clearFavorites: () => void;
}

export const useFavoritesStore = create<FavoritesState>()(
  persist(
    (set, get) => ({
      favorites: [],
      addFavorite: (attraction) => {
        if (!get().isFavorited(attraction.id || "")) {
          set({ favorites: [...get().favorites, attraction] });
        }
      },
      removeFavorite: (id) => {
        set({ favorites: get().favorites.filter((f) => f.id !== id) });
      },
      toggleFavorite: (attraction) => {
        if (get().isFavorited(attraction.id || "")) {
          get().removeFavorite(attraction.id || "");
        } else {
          get().addFavorite(attraction);
        }
      },
      isFavorited: (id) => get().favorites.some((f) => f.id === id),
      clearFavorites: () => set({ favorites: [] }),
    }),
    {
      name: "taiwan-tourism-favorites",
      storage: createJSONStorage(() => localStorage),
    }
  ),
);

interface ItineraryItem extends Attraction {
  order: number;
}

interface ItineraryState {
  itinerary: ItineraryItem[];
  addToItinerary: (attraction: Attraction) => void;
  removeFromItinerary: (id: string) => void;
  reorderItinerary: (ids: string[]) => void;
  clearItinerary: () => void;
  isInItinerary: (id: string) => boolean;
}

export const useItineraryStore = create<ItineraryState>()(
  persist(
    (set, get) => ({
      itinerary: [],
      addToItinerary: (attraction) => {
        if (!get().isInItinerary(attraction.id || "")) {
          set({
            itinerary: [
              ...get().itinerary,
              { ...attraction, order: get().itinerary.length + 1 },
            ],
          });
        }
      },
      removeFromItinerary: (id) => {
        set({
          itinerary: get()
            .itinerary.filter((i) => i.id !== id)
            .map((i, idx) => ({ ...i, order: idx + 1 })),
        });
      },
      reorderItinerary: (ids) => {
        set({
          itinerary: ids
            .map((id) => get().itinerary.find((i) => i.id === id))
            .filter((i): i is ItineraryItem => i !== undefined)
            .map((i, idx) => ({ ...i, order: idx + 1 })),
        });
      },
      clearItinerary: () => set({ itinerary: [] }),
      isInItinerary: (id) => get().itinerary.some((i) => i.id === id),
    }),
    {
      name: "taiwan-tourism-itinerary",
      storage: createJSONStorage(() => localStorage),
    }
  ),
);

interface ChatState {
  conversationId: string | null;
  setConversationId: (id: string) => void;
  messages: any[];
  addMessage: (msg: any) => void;
  clearMessages: () => void;
}

export const useChatStore = create<ChatState>((set) => ({
  conversationId: null,
  setConversationId: (id) => set({ conversationId: id }),
  messages: [],
  addMessage: (msg) => set((state) => ({ messages: [...state.messages, msg] })),
  clearMessages: () => set({ messages: [] }),
}));

interface UIState {
  sidebarOpen: boolean;
  setSidebarOpen: (open: boolean) => void;
  theme: "light" | "dark";
  setTheme: (theme: "light" | "dark") => void;
  language: "zh-TW" | "en" | "ja";
  setLanguage: (language: "zh-TW" | "en" | "ja") => void;
}

export const useUIStore = create<UIState>((set) => ({
  sidebarOpen: true,
  setSidebarOpen: (open) => set({ sidebarOpen: open }),
  theme: "light",
  setTheme: (theme) => set({ theme }),
  language: "zh-TW",
  setLanguage: (language) => set({ language }),
}));
