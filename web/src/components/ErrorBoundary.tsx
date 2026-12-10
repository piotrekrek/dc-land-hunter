import { CircleAlert } from "lucide-react";
import { Component, type ErrorInfo, type ReactNode } from "react";

import { Button } from "@/components/ui/button";

import { EmptyState } from "./EmptyState";

interface Props {
  /** The screen shown (the route's path). A new value clears the error, so the next screen gets a fresh try. */
  resetKey: string;
  children: ReactNode;
}

interface State {
  error: Error | null;
  /** The resetKey the error happened on. */
  errorKey: string | null;
}

/**
 * Without a boundary, React unmounts the whole app on an uncaught render or effect error and leaves a blank page.
 * This one shows a Polish message instead and logs the error to the console.
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null, errorKey: null };

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { error };
  }

  static getDerivedStateFromProps(props: Props, state: State): Partial<State> | null {
    if (state.error && state.errorKey === null) return { errorKey: props.resetKey };
    if (state.error && state.errorKey !== props.resetKey) return { error: null, errorKey: null };
    return null;
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Błąd widoku:", error, info.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <EmptyState icon={CircleAlert} tone="bad" title="Coś poszło nie tak przy wyświetlaniu tej strony" className="mt-24">
        <p>Odśwież stronę. Jeśli błąd się powtarza, wróć do listy lokalizacji i spróbuj ponownie.</p>
        <Button className="mt-4" onClick={() => window.location.reload()}>
          Odśwież stronę
        </Button>
      </EmptyState>
    );
  }
}
