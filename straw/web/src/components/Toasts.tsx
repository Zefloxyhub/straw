import {
  createContext,
  useCallback,
  useContext,
  useState,
  type ReactNode,
} from "react";

type Kind = "ok" | "err" | "";
interface Toast {
  id: number;
  msg: string;
  kind: Kind;
}

interface ToastApi {
  ok: (msg: string) => void;
  fail: (msg: string) => void;
}

const Ctx = createContext<ToastApi>({ ok: () => {}, fail: () => {} });
export const useToast = () => useContext(Ctx);

let seq = 0;

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);

  const push = useCallback((msg: string, kind: Kind) => {
    const id = ++seq;
    setItems((xs) => [...xs, { id, msg, kind }]);
    window.setTimeout(() => {
      setItems((xs) => xs.filter((t) => t.id !== id));
    }, 3400);
  }, []);

  const api: ToastApi = {
    ok: (m) => push(m, "ok"),
    fail: (m) => push(m, "err"),
  };

  return (
    <Ctx.Provider value={api}>
      {children}
      <div className="toasts">
        {items.map((t) => (
          <div key={t.id} className={"toast " + t.kind}>
            {t.msg}
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}
