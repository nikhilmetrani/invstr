import { useLocation, useNavigate } from "react-router-dom";
import { Button, IconButton } from "../ui";

/** Back to the page you came from; opened directly (no in-app history), it goes Home. `inline` is the icon-only form at the start of the ticker row. */
export default function BackButton({ inline }: { inline?: boolean }) {
  const navigate = useNavigate();
  const { key } = useLocation();
  const go = () => (key === "default" ? navigate("/") : navigate(-1));
  if (inline) return <IconButton icon="back" label="Back" className="stock-back-icon" title="Back" onClick={go} />;
  return (
    <div className="stock-back">
      <Button kind="quiet" size="sm" icon="back" onClick={go}>Back</Button>
    </div>
  );
}
