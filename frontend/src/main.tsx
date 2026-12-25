import { createRoot } from "react-dom/client";
import "@fontsource-variable/inter-tight";
import "@fontsource-variable/geist-mono";
import "@fontsource-variable/oxanium";
import "@fontsource-variable/newsreader";
import App from "./App";
import "./styles.css";
import "./polish.css";
createRoot(document.getElementById("root")!).render(<App />);
