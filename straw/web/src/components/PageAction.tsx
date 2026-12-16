import {
  createContext,
  useContext,
  useEffect,
  type Dispatch,
  type ReactNode,
  type SetStateAction,
} from "react";

// Lets a section render a button into the page header's action slot.
const SetActionCtx = createContext<Dispatch<SetStateAction<ReactNode>>>(
  () => {},
);

export function PageActionProvider({
  value,
  children,
}: {
  value: Dispatch<SetStateAction<ReactNode>>;
  children: ReactNode;
}) {
  return <SetActionCtx.Provider value={value}>{children}</SetActionCtx.Provider>;
}

/** Render `node` into the page header action slot while this section is mounted. */
export function usePageAction(factory: () => ReactNode, deps: unknown[]) {
  const setAction = useContext(SetActionCtx);
  useEffect(() => {
    setAction(factory());
    return () => setAction(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
}
