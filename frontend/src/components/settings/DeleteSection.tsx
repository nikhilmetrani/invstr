import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { deleteAccount, type AccountSummary } from "../../api";
import { forgetLastAccount } from "../../account";
import { Button } from "../ui";
import Icon from "../Icon";
import { SECTION_TITLES } from "./settingsForm";
import { SettingsSection } from "./Section";

/** The two-step delete: a button, then the confirm text with Delete and Cancel. */
export default function DeleteSection({ id, name, onDeleted }: { id: number; name: string; onDeleted: () => void }) {
  const qc = useQueryClient();
  const [asking, setAsking] = useState(false);
  const del = useMutation({
    mutationFn: () => deleteAccount(id),
    onSuccess: async () => {
      // Drop the account from the caches first, so the "/" redirect never reads it as the last used one.
      forgetLastAccount(id);
      qc.setQueryData<AccountSummary[]>(["accounts"], (old) => old?.filter((a) => a.id !== id));
      qc.removeQueries({ queryKey: ["account-settings", id] });
      onDeleted();
      await qc.invalidateQueries();
    },
  });
  return (
    <SettingsSection id="delete" title={SECTION_TITLES.delete}
      description="Removes its cash, holdings, orders, trades and value history for good. Signals and watchlists stay.">
      {!asking ? (
        <Button kind="quiet" size="sm" className="quiet-danger" onClick={() => setAsking(true)}><Icon name="trash" />Delete account</Button>
      ) : (
        <div className="confirm" role="group" aria-label="Delete account">
          <p className="small">Delete <b>{name}</b>? Its cash, holdings, orders, trades and value history are removed for good.
            Signals and watchlists stay.</p>
          <Button kind="danger" disabled={del.isPending} onClick={() => del.mutate()}>
            <Icon name="trash" />{del.isPending ? "Deleting…" : `Delete ${name}`}</Button>
          <Button kind="quiet" size="sm" onClick={() => setAsking(false)}><Icon name="x" />Cancel</Button>
          {del.isError && <p className="error" role="alert">{del.error.message}</p>}
        </div>
      )}
    </SettingsSection>
  );
}
