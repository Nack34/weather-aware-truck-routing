export default function App() {
  return (
    <div className="app">
      <aside className="sidebar">
        <header className="brand">
          <div className="logo" aria-hidden>
            🚚
          </div>
          <div>
            <h1>Weather-Aware Truck Routing</h1>
            <p>Safest route by weather, load and travel time</p>
          </div>
        </header>
      </aside>
      <main className="map-area">
        <div className="map" />
      </main>
    </div>
  );
}
