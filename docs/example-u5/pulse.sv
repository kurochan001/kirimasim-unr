module pulse(input logic clk, en, output logic q);
  logic state = 1'b0;
  always_ff @(posedge clk) if (en) state <= !state;
  assign q = state;
endmodule
