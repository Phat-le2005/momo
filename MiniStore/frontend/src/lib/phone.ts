export const phoneHint = "Nhập số điện thoại Việt Nam, ví dụ 090 123 4567 hoặc +84 90 123 4567.";

export function validVietnamesePhone(value: string): boolean {
  const compact = value.trim().replace(/[ .-]/g, "");
  return /^(?:0|\+84)(?:[35789][0-9]{8}|2[0-9]{9})$/.test(compact);
}
