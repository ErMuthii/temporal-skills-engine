export type ReviewQueue = "development" | "train_pool";

export function queueUrl(url: string, queue: ReviewQueue): string {
  if (queue === "development") return url;
  return `${url}${url.includes("?") ? "&" : "?"}queue=train_pool`;
}

export function queueName(queue: ReviewQueue): string {
  return queue === "train_pool" ? "Training pool" : "Development";
}
