module toggles(input logic clk, en);
  logic [1:0] q = 2'b01;
  logic r;
  logic pulse = 1'b0;
  logic w;
  always_ff @(posedge clk) begin
    if (en) q <= ~q;
    r <= en;
  end
  always @(posedge clk) begin
    pulse = 1'b1;
    pulse = 1'b0;
  end
  assign w = en && q[0];
endmodule
