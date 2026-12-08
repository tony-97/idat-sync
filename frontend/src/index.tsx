import { hydrate, render } from "@solidjs/web";
import "./styles/global.css";
import { App } from "./App";
import { initBridge } from "./bridge";

initBridge();

const root = document.getElementById("root");
if (root) {
  if (root.firstElementChild) {
    hydrate(() => <App />, root);
  } else {
    render(() => <App />, root);
  }
}
