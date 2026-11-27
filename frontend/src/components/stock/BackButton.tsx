import { useLocation, useNavigate } from "react-router-dom";
import { IconButton } from "../ui";

/** Back to the page you came from; opened directly (no in-app history), it goes Home. Always icon-only, at the start of the ticker row. */
export default function BackButton() {
  const navigate = useNavigate();
  const { key } = useLocation();
  return <IconButton icon="back" label="Back" className="stock-back-icon" title="Back" onClick={() => (key === "default" ? navigate("/") : navigate(-1))} />;
}
