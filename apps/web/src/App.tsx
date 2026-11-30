const apiBase = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

export default function App() {
  return (
    <main>
      <h1>Website Intelligence</h1>
      <p>API: {apiBase}</p>
    </main>
  );
}