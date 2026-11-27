import { useLocation, useNavigate } from "react-router-dom";
import { Button } from "../ui";

/** "‹ Back" at the start of the ticker row, the same in every state: to the page you came from, or Home when opened directly. */
export default function BackButton() {
  const navigate = useNavigate();
  const { key } = useLocation();
  return <Button kind="quiet" size="sm" icon="back" className="stock-back" onClick={() => (key === "default" ? navigate("/") : navigate(-1))}>Back</Button>;
}
