interface Gesture {
  enter(): void;
  exit(): void;
}

export class GestureState {
  constructor(private active: Gesture) {}

  transition(next: Gesture): void {
    if (next !== this.active) {
      this.active.exit();
      this.active = next;
      this.active.enter();
    }
  }
}
