// Aturan bersama pelindung penutupan Jendela/Tab Koordinator.
// Koordinator tidak boleh ditutup jika:
//   (a) masih ada worker terbuka di workspace (space) yang sama, ATAU
//   (b) koordinator masih sedang bekerja (status === "working").

export function coordinatorCloseBlockReason(terms, ps, ags, coordAddr) {
  const coordTerm = terms.find(t => t.address === coordAddr);
  if (!coordTerm || coordTerm.state === "finished") return null;
  const labels = coordTerm.labels || {};
  if (labels["harness.role"] !== "coordinator") return null;

  const spaceId = labels["harness.space"] || labels["herdr.space"];
  const workers = terms.filter(t =>
    t.labels?.["harness.role"] === "worker" &&
    (t.labels?.["harness.space"] || t.labels?.["herdr.space"]) === spaceId &&
    t.state !== "finished");

  const ag = ags.find(a => a.address === coordAddr);
  const pane = ps.find(p => p.terminal === coordAddr);
  const st = ag?.status || pane?.status || (typeof coordTerm.status === "string" ? coordTerm.status : null);

  if (workers.length > 0) {
    return `Masih ada ${workers.length} worker terbuka di workspace ini. Tutup worker dulu lewat tombol Close pada kartu worker atau tombol × di pane worker-nya, baru jendela Koordinator bisa ditutup.`;
  }
  if (st === "working") {
    return "Koordinator sedang bekerja. Tunggu giliran pekerjaannya selesai sebelum menutup jendela Koordinator.";
  }
  return null;
}

export function tabCloseBlockReason(terms, ps, ags, tabId) {
  const paneTerms = ps.filter(p => p.tab === tabId && p.terminal).map(p => p.terminal);
  for (const addr of paneTerms) {
    const t = terms.find(x => x.address === addr && x.state !== "finished");
    if (t?.labels?.["harness.role"] === "coordinator") {
      return coordinatorCloseBlockReason(terms, ps, ags, addr);
    }
  }
  return null;
}
