import { Component, type ReactNode } from "react";

/** Shows a message instead of a blank page if something breaks. */
export class Safety extends Component<{ children: ReactNode }, { broken: boolean }> {
  state = { broken: false };

  static getDerivedStateFromError() {
    return { broken: true };
  }

  render() {
    if (!this.state.broken) return this.props.children;
    return (
      <div role="alert" className="mx-auto flex max-w-xl flex-col items-start gap-4 px-5 py-16">
        <h1 className="text-title font-extrabold">This page stopped working</h1>
        <p>Your database is not affected. Load the page again to continue.</p>
        <button type="button" onClick={() => window.location.reload()} className="rounded-box bg-teal px-4 py-2 font-bold text-white hover:bg-deep">Load again</button>
      </div>
    );
  }
}
