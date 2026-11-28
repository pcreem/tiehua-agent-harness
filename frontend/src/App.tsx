import { BrowserRouter as Router, Routes, Route } from "react-router-dom";
import HomePage from "@/pages/HomePage";
import ChatPage from "@/pages/ChatPage";
import ExplorePage from "@/pages/ExplorePage";
import ItineraryPage from "@/pages/ItineraryPage";
import AgentLabPage from "@/pages/AgentLabPage";
import AboutPage from "@/pages/AboutPage";
import AttractionDetailPage from "@/pages/AttractionDetailPage";
import Navbar from "@/components/layout/Navbar";
import Footer from "@/components/layout/Footer";

function App() {
  return (
    <Router>
      <div className="min-h-screen flex flex-col">
        <Navbar />
        <main className="flex-1 max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <Routes>
            <Route path="/" element={<HomePage />} />
            <Route path="/chat" element={<ChatPage />} />
            <Route path="/explore" element={<ExplorePage />} />
            <Route path="/itinerary" element={<ItineraryPage />} />
            <Route path="/agent-lab" element={<AgentLabPage />} />
            <Route path="/about" element={<AboutPage />} />
            <Route path="/attractions/:id" element={<AttractionDetailPage />} />
          </Routes>
        </main>
        <Footer />
      </div>
    </Router>
  );
}

export default App;
