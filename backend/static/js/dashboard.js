const menuToggle = document.getElementById("menuToggle");
const sidebar = document.querySelector(".sidebar");
const closeMenu = document.getElementById("closeMenu");

if (menuToggle && sidebar) {
  menuToggle.addEventListener("click", function () {
    sidebar.classList.toggle("active");
  });
}

if (closeMenu && sidebar) {
  closeMenu.addEventListener("click", function () {
    sidebar.classList.remove("active");
  });
}
