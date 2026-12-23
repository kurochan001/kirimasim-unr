// Counts from 0 to 9 and starts again. The example of docs/user-guide.ja.md.
module counter (
  input  logic clk,
  input  logic rst_n,
  input  logic en,
  output logic done
);
  logic [3:0] c = '0;

  assign done = c == 4'd9;

  always_ff @(posedge clk) begin
    if (!rst_n) c <= '0;
    else if (en) begin
      if (c == 4'd9) c <= '0;
      else if (c > 4'd9) c <= 4'd1;
      else c <= c + 4'd1;
    end
  end
endmodule
