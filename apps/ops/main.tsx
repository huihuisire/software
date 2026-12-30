import { createRoot } from "react-dom/client";
import "../../packages/ui/style.css";
import { Workspace } from "./Workspace";
createRoot(document.getElementById("root")!).render(<Workspace />);
