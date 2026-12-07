export type BriefingOperation = "latest" | "detail" | "history" | "create";

export class BriefingOperationGate {
  private active: AbortController | null = null;
  private uncertain = false;

  begin(operation: BriefingOperation): AbortController | null {
    if (this.active || (operation === "create" && this.uncertain)) return null;
    const controller = new AbortController();
    this.active = controller;
    return controller;
  }

  finish(controller: AbortController, uncertain = false): void {
    if (this.active !== controller) return;
    this.uncertain ||= uncertain;
    this.active = null;
  }

  cancel(): void {
    this.active?.abort();
    this.active = null;
  }
}

export const GENERATION_UNCERTAIN = "생성 결과를 확인하지 못했습니다. 서버에서 작업이 계속되거나 이미 저장되었을 수 있습니다. 최신 브리핑과 이력을 확인하세요. 이 화면에서는 추가 생성을 제한합니다.";
