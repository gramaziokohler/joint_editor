// A Knob moves the picture it names: <img id="joint" src=".../depth-20.png">, one capture per value.
for (const input of document.querySelectorAll(".knob input[data-moves]")) {
  const picture = document.getElementById(input.dataset.moves);
  const at = (value) => picture.src.replace(/-\d+\.png$/, `-${value}.png`);
  for (let value = +input.min; value <= +input.max; value += +input.step) new Image().src = at(value);
  const show = () => {
    input.nextElementSibling.value = `${input.value} mm`;
    picture.src = at(input.value);
  };
  input.addEventListener("input", show);
  show(); // a reload can bring back an earlier value
}
