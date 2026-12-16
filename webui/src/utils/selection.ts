// A drag that ends in a text selection also ends in a click on the element
// under the pointer, so table row activation must stand down while the user
// has just selected cell text; otherwise copying from a row opens it instead.
export function hasActiveTextSelection(): boolean {
  const selection = window.getSelection();
  return selection !== null && !selection.isCollapsed && selection.toString().length > 0;
}
